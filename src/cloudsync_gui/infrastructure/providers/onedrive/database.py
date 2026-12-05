"""The OneDrive client's sync database (``items.sqlite3``): is it usable?

The client records there every item it has synchronized. Without that
record (client v2.5.12, ``src/itemdb.d`` and ``src/main.d``):

* a missing database is silently created anew, and the next run merges
  both sides as a first run would: files deleted on one side come back;
* a damaged one stops every run ("The database file appears to be
  corrupt", "… does not appear to be a valid SQLite database"), and even
  ``--resync`` cannot remove it, since it first opens it to check that no
  other client uses it.

So a damaged database is set aside, never deleted, and the account is
then treated as one whose database is missing (D36).
"""

import logging
import sqlite3
from enum import Enum, auto
from pathlib import Path

_log = logging.getLogger(__name__)

DAMAGED_SUFFIX = ".damaged"
"""Appended to the database (and its ``-wal``/``-shm`` files) set aside."""

_COMPANIONS = ("-wal", "-shm", "")
"""SQLite's write-ahead log and shared memory belong with the database.
They are moved first: a log left beside a new database could be applied
to it."""

_DAMAGED_CODES = frozenset({sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB})
"""Errors that mean the file itself is damaged, not that it is busy,
unreadable for permissions, or on a failing disk."""

_BUSY_TIMEOUT = 2.0
"""Seconds to wait for a client that is writing the database."""


class DatabaseHealth(Enum):
    ABSENT = auto()
    """No database, or one without the client's ``item`` table: the client
    starts from scratch, as on a first run."""
    USABLE = auto()
    DAMAGED = auto()
    UNCHECKED = auto()
    """It could not be read for another reason (busy, permissions): the
    client is left to report it."""


def check_database(path: Path) -> DatabaseHealth:
    """Whether the database at ``path`` can be used by the client.

    Only its header, its schema and the first row are read, so the check
    stays quick for large accounts; damage deeper in the file is reported
    by the client itself (see ``output.is_database_damaged``). The
    connection is read-only: SQLite refuses every write through it, and it
    still reads a write-ahead log a crashed client left behind.
    """
    if not path.exists():
        return DatabaseHealth.ABSENT
    if not path.is_file():
        return DatabaseHealth.DAMAGED
    try:
        connection = sqlite3.connect(
            f"{path.as_uri()}?mode=ro", uri=True, timeout=_BUSY_TIMEOUT
        )
    except sqlite3.Error as error:
        return _health_after(error, path)
    try:
        connection.execute("PRAGMA user_version").fetchone()
        tables = connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = 'item'"
        ).fetchone()
        if tables[0] == 0:
            return DatabaseHealth.ABSENT
        # Every column: a narrower query is answered from an index alone,
        # without reading the table.
        connection.execute("SELECT * FROM item LIMIT 1").fetchall()
    except sqlite3.Error as error:
        return _health_after(error, path)
    finally:
        connection.close()
    return DatabaseHealth.USABLE


def _health_after(error: sqlite3.Error, path: Path) -> DatabaseHealth:
    code = getattr(error, "sqlite_errorcode", None)
    if code is not None and code & 0xFF in _DAMAGED_CODES:
        _log.warning("The OneDrive database %s is damaged: %s", path, error)
        return DatabaseHealth.DAMAGED
    _log.warning("Could not check the OneDrive database %s: %s", path, error)
    return DatabaseHealth.UNCHECKED


def set_aside(path: Path) -> Path:
    """Rename a damaged database out of the client's way; where it went.

    Its ``-wal`` and ``-shm`` files go with it, so the copy can still be
    examined. A copy set aside earlier is replaced: only the latest is kept.

    Raises:
        OSError: A file could not be renamed.
    """
    target = path.with_name(path.name + DAMAGED_SUFFIX)
    for companion in _COMPANIONS:
        source = path.with_name(path.name + companion)
        destination = target.with_name(target.name + companion)
        if source.exists():
            source.replace(destination)
        else:
            # A log of an earlier copy does not belong to this one.
            destination.unlink(missing_ok=True)
    _log.warning("Set the damaged OneDrive database aside as %s", target)
    return target
