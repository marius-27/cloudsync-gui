"""Arranging the versions an engine kept after a conflict (D32).

Both engines leave every version in the account's local folder, and on the
next run carry whatever is changed there to the cloud:

- rclone bisync renames the versions ``<name>.conflict<n>`` (both, or only
  the loser when a winner keeps ``<name>``);
- the OneDrive client gives ``<name>`` the online version and keeps this
  computer's as ``<stem>-<device>-safeBackup-<nnnn><ext>`` (or only the
  backup, when the file was deleted online).

The decisions:

- Keep both: the online version gets the file's own name and this
  computer's a clear one, ``<stem> (local YYYY-MM-DD)<ext>``; if this
  computer's version already holds the name, the online one is renamed
  ``(online …)``.
- Keep this computer's version, or the online one: the other version is
  moved into ``backups/<account>/<date-time>/`` beside the download
  backups (D13), keeping its place in the folder, and the kept one gets the
  file's name. The engine then removes the other version online (Drive's
  trash, OneDrive's recycle bin, D24). Without an online version (deleted
  online, or not reported), keeping the online one means not keeping this
  computer's: it is moved aside.

Nothing is overwritten or deleted: a name already taken stops the
resolution, and a step that fails undoes the earlier ones.
"""

import contextlib
import errno
import os
import posixpath
import shutil
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.contracts import ConflictResolver
from cloudsync_gui.domain.models import CloudAccount, ConflictChoice, SyncConflict
from cloudsync_gui.infrastructure.providers.google_drive.backups import (
    default_backup_root,
    new_backup_dir,
)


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
    """Moves versions in the account's local folder; nothing is deleted."""

    def __init__(
        self,
        backup_root: Path | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._backup_root = backup_root or default_backup_root()
        self._clock = clock

    @property
    def backup_root(self) -> Path:
        """Where versions left out are moved, one folder per account."""
        return self._backup_root

    def supports(self, choice: ConflictChoice) -> bool:
        return isinstance(choice, ConflictChoice)

    def can_resolve(self, conflict: SyncConflict, choice: ConflictChoice) -> bool:
        local, online, path = conflict.local_copy, conflict.online_copy, conflict.path
        if local is None:
            return False  # this computer's version cannot be found
        if choice is ConflictChoice.KEEP_BOTH:
            # Already at the name, the local one stays: the online one must
            # be known, to be renamed.
            return local != path or (online is not None and online != path)
        if choice is ConflictChoice.KEEP_LOCAL:
            return local != online and (online is not None or local != path)
        return local != online  # KEEP_ONLINE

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

        def inside(relative: PurePosixPath) -> Path:
            return root.joinpath(*relative.parts)

        moves: list[tuple[Path, Path]] = []
        if choice is ConflictChoice.KEEP_BOTH:
            if local == path:
                assert online is not None
                renamed = clear_name(path, "online", conflict.detected_at, root)
                moves.append((inside(online), inside(renamed)))
            else:
                if online is not None and online != path:
                    moves.append((inside(online), inside(path)))
                renamed = clear_name(path, "local", conflict.detected_at, root)
                moves.append((inside(local), inside(renamed)))
        else:
            keep_local = choice is ConflictChoice.KEEP_LOCAL
            kept, left_out = (local, online) if keep_local else (online, local)
            backups = new_backup_dir(self._backup_root, account.id, self._clock())
            if left_out is not None:
                moves.append((inside(left_out), backups.joinpath(*left_out.parts)))
            if kept is not None and kept != path:
                moves.append((inside(kept), inside(path)))
        move_all(moves)


def _check_version(root: Path, version: PurePosixPath) -> None:
    if version.is_absolute() or ".." in version.parts:
        raise OSError(f"{version} is outside the account's folder")
    file = root.joinpath(*version.parts)
    if file.is_symlink() or not file.is_file():
        raise OSError(f"{version} is no longer there as a file")


def _move(source: Path, target: Path) -> None:
    """Move a file, also to another file system; never over an existing one."""
    if os.path.lexists(target):
        raise FileExistsError(f"{target} already exists")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.rename(source, target)
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        # Another disk: a complete, flushed copy first, then the original.
        try:
            shutil.copy2(source, target)
            with open(target, "rb") as copy:
                os.fsync(copy.fileno())
        except OSError:
            with contextlib.suppress(OSError):
                target.unlink()
            raise
        source.unlink()


def move_all(moves: list[tuple[Path, Path]]) -> None:
    """Make each move in turn; undo the earlier ones if one fails.

    A move never replaces an existing file, and works across file systems.
    """
    done: list[tuple[Path, Path]] = []
    try:
        for source, target in moves:
            _move(source, target)
            done.append((source, target))
    except OSError:
        for source, target in reversed(done):
            with contextlib.suppress(OSError):
                _move(target, source)
        raise
