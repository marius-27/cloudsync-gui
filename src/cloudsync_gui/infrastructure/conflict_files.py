"""Arranging the versions an engine kept after a conflict (D32).

Both engines leave every version in the account's local folder, and on the
next run carry whatever is changed there to the cloud:

- rclone bisync renames the versions ``<name>.conflict<n>`` (both, or only
  the loser when a winner keeps ``<name>``);
- the OneDrive client gives ``<name>`` the online version and keeps this
  computer's as ``<stem>-<device>-safeBackup-<nnnn><ext>``.

"Keep both" gives the online version the file's own name and this
computer's a clear one, ``<stem> (local YYYY-MM-DD)<ext>``; if this
computer's version already holds the name, the online one is the one
renamed ``(online …)``. Files are only renamed, never overwritten: a name
already taken by something else stops the resolution.
"""

import contextlib
import os
import posixpath
from datetime import datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.contracts import ConflictResolver
from cloudsync_gui.domain.models import CloudAccount, ConflictChoice, SyncConflict


def clear_name(
    path: PurePosixPath, label: str, day: datetime, taken: Path
) -> PurePosixPath:
    """``<stem> (<label> <date>)<ext>`` beside ``path``, unused under ``taken``.

    A name in use gets a number: ``plan (local 2026-12-01 2).txt``.
    """
    stem, extension = posixpath.splitext(path.name)
    date = day.astimezone().strftime("%Y-%m-%d")
    number = 1
    while True:
        suffix = f" {number}" if number > 1 else ""
        candidate = path.with_name(f"{stem} ({label} {date}{suffix}){extension}")
        if not os.path.lexists(taken / candidate):
            return candidate
        number += 1


class LocalConflictResolver(ConflictResolver):
    """Renames versions in the account's local folder; nothing is deleted."""

    def supports(self, choice: ConflictChoice) -> bool:
        return choice is ConflictChoice.KEEP_BOTH

    def can_resolve(self, conflict: SyncConflict, choice: ConflictChoice) -> bool:
        if choice is not ConflictChoice.KEEP_BOTH or conflict.local_copy is None:
            return False
        # This computer's version already has the name: the online one must
        # be known to be renamed.
        return conflict.local_copy != conflict.path or (
            conflict.online_copy is not None and conflict.online_copy != conflict.path
        )

    def resolve(
        self, account: CloudAccount, conflict: SyncConflict, choice: ConflictChoice
    ) -> None:
        if not self.can_resolve(conflict, choice):
            raise OSError("What is known about the versions is not enough for this")
        root = account.sync_target.local_path
        local, online, path = conflict.local_copy, conflict.online_copy, conflict.path
        assert local is not None
        for version in (local, online):
            if version is not None:
                _check_version(root, version)

        moves: list[tuple[PurePosixPath, PurePosixPath]] = []
        if local == path:
            assert online is not None
            moves.append(
                (online, clear_name(path, "online", conflict.detected_at, root))
            )
        else:
            if online is not None and online != path:
                moves.append((online, path))
            moves.append((local, clear_name(path, "local", conflict.detected_at, root)))
        _move_all(root, moves)


def _check_version(root: Path, version: PurePosixPath) -> None:
    if version.is_absolute() or ".." in version.parts:
        raise OSError(f"{version} is outside the account's folder")
    file = root.joinpath(*version.parts)
    if file.is_symlink() or not file.is_file():
        raise OSError(f"{version} is no longer there as a file")


def _move_all(root: Path, moves: list[tuple[PurePosixPath, PurePosixPath]]) -> None:
    """Rename each version in turn; undo the earlier ones if one fails."""
    done: list[tuple[Path, Path]] = []
    try:
        for source, target in moves:
            old, new = root.joinpath(*source.parts), root.joinpath(*target.parts)
            if os.path.lexists(new):
                raise FileExistsError(f"{target} already exists")
            os.rename(old, new)
            done.append((old, new))
    except OSError:
        for old, new in reversed(done):
            with contextlib.suppress(OSError):
                os.rename(new, old)
        raise
