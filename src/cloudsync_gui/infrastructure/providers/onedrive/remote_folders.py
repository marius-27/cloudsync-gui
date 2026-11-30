"""The OneDrive folders the client knows, read from its database (D27).

The client has no command that lists online folders. It keeps every item it
knows in ``items.sqlite3`` in the account's configuration directory, so the
folders are read from there, **read-only**: the database is the client's,
and nothing here may ever change it.

The layout was checked in the source of client v2.5.12 (``src/itemdb.d``):
table ``item`` with ``driveId``, ``id``, ``name``, ``type`` (``file``,
``dir``, ``remote``, ``root``, ``unknown``) and ``parentId``. The account's
root is the item named ``root`` of type ``root`` without a parent; a
``remote`` item is a shortcut to a shared folder, standing for the item
``remoteDriveId``/``remoteId`` (as ``selectByPath`` does). Anything else is
reported as unreadable instead of guessed.
"""

import sqlite3
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models import FolderListing, FolderListingFailure

NOT_SYNCHRONIZED_YET = (
    "OneDrive's folders are known once this account has synchronized at least "
    "once. Until then, folders can be chosen from the folder on this computer."
)
UNREADABLE = (
    "The OneDrive client's list of folders could not be read ({reason}). "
    "Folders can still be chosen from the folder on this computer."
)

_REQUIRED_COLUMNS = frozenset(
    {"driveId", "id", "name", "type", "parentId", "remoteDriveId", "remoteId"}
)
_KNOWN_TYPES = frozenset({"file", "dir", "remote", "root", "unknown"})
_BUSY_TIMEOUT = 2.0
"""Seconds to wait while the client is writing."""


@dataclass(frozen=True, slots=True)
class _Item:
    drive_id: str
    item_id: str


class _UnreadableError(Exception):
    pass


def list_known_folders(
    database: Path, folder: PurePosixPath | None
) -> FolderListing | FolderListingFailure:
    """The folders directly inside ``folder`` (None: the root) that the
    client's database at ``database`` knows."""
    if not database.is_file():
        return FolderListingFailure(NOT_SYNCHRONIZED_YET)
    try:
        # mode=ro: SQLite itself refuses every write through this connection.
        connection = sqlite3.connect(
            f"{database.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT
        )
    except sqlite3.Error as error:
        return FolderListingFailure(UNREADABLE.format(reason=error))
    try:
        _check_layout(connection)
        parent = _root(connection)
        if folder is not None:
            for name in folder.parts:
                found = _child_folder(connection, parent, name)
                if found is None:
                    return FolderListingFailure(
                        f"The folder {folder} is not known to the OneDrive client."
                    )
                parent = found
        return FolderListing(folder, _folder_names(connection, parent))
    except _UnreadableError as error:
        return FolderListingFailure(UNREADABLE.format(reason=error))
    except sqlite3.Error as error:
        return FolderListingFailure(UNREADABLE.format(reason=error))
    finally:
        connection.close()


def _check_layout(connection: sqlite3.Connection) -> None:
    columns = {row[1] for row in connection.execute("PRAGMA table_info(item)")}
    if not columns:
        raise _UnreadableError("no item table")
    missing = _REQUIRED_COLUMNS - columns
    if missing:
        raise _UnreadableError(f"missing columns: {', '.join(sorted(missing))}")
    unknown = {
        row[0]
        for row in connection.execute("SELECT DISTINCT type FROM item")
        if row[0] not in _KNOWN_TYPES
    }
    if unknown:
        raise _UnreadableError(
            f"unknown item types: {', '.join(sorted(map(str, unknown)))}"
        )


def _root(connection: sqlite3.Connection) -> _Item:
    rows = connection.execute(
        "SELECT driveId, id FROM item "
        "WHERE name = 'root' AND type = 'root' AND parentId IS NULL"
    ).fetchall()
    if not rows:
        raise _UnreadableError("no root folder yet")
    if len(rows) > 1:
        raise _UnreadableError("several drives, which one is this account's is unclear")
    return _Item(*rows[0])


def _target(connection: sqlite3.Connection, row: tuple[str, ...]) -> _Item | None:
    """The folder an item stands for: itself, or a shortcut's target."""
    drive_id, item_id, item_type, remote_drive, remote_id = row
    if item_type == "dir":
        return _Item(drive_id, item_id)
    if item_type != "remote" or remote_drive is None or remote_id is None:
        return None
    target = connection.execute(
        "SELECT type FROM item WHERE driveId = ? AND id = ?",
        (remote_drive, remote_id),
    ).fetchone()
    # Only shared folders; a shortcut to a shared file is no folder.
    if target is None or target[0] not in ("dir", "root"):
        return None
    return _Item(remote_drive, remote_id)


def _children(connection: sqlite3.Connection, parent: _Item) -> list[tuple[str, ...]]:
    return connection.execute(
        "SELECT name, driveId, id, type, remoteDriveId, remoteId FROM item "
        "WHERE driveId = ? AND parentId = ? AND type IN ('dir', 'remote')",
        (parent.drive_id, parent.item_id),
    ).fetchall()


def _child_folder(
    connection: sqlite3.Connection, parent: _Item, name: str
) -> _Item | None:
    for row in _children(connection, parent):
        if row[0] == name:
            return _target(connection, row[1:])
    return None


def _folder_names(connection: sqlite3.Connection, parent: _Item) -> tuple[str, ...]:
    return tuple(
        row[0]
        for row in _children(connection, parent)
        if _target(connection, row[1:]) is not None
    )
