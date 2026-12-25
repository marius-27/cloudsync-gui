"""The files the application kept aside, as the backups window lists them (D37).

Two things move a local file into ``backups/<account>/<date-time>/``,
keeping its place in the folder: a Google Drive download replacing a local
file that differs (D13), and a conflict decision leaving a version out
(D32). Each run or decision has its own folder, named after its local start
time, with a numbered suffix when a name was taken (``..._2``).

Links are never followed, so a link placed there cannot make the window
list or restore a file from elsewhere. Restoring moves a kept file back to
its place; a file already there is kept aside first, the same way, so
nothing is ever overwritten or deleted. Kept files the user no longer wants
go to the desktop's trash, from where they can still be recovered; they are
never deleted outright.

The OneDrive client keeps its own copies in the synchronized folder itself,
next to the file (``<stem>-<device>-safeBackup-<nnnn><ext>``, D32). They
can be found and listed too, but are left to the conflicts window and the
file manager: they are synchronized like any other file.
"""

import logging
import os
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QFile

from cloudsync_gui.domain.models import AccountId, KeptBackup
from cloudsync_gui.domain.models.account import is_safe_account_id
from cloudsync_gui.infrastructure.conflict_files import move_all
from cloudsync_gui.infrastructure.providers.google_drive.backups import (
    new_backup_dir,
)

_log = logging.getLogger(__name__)

_SAFE_BACKUP_NAME = re.compile(r".+-.+-safeBackup-\d{4}(?:\.[^.]*)?", re.DOTALL)
"""``<stem>-<device>-safeBackup-<nnnn><ext>``, as the OneDrive client
v2.5.12 names the copies it keeps (``safeBackup`` in src/util.d)."""

_SAFE_BACKUP_PARTS = re.compile(
    r"(?P<before>.+-.+)-safeBackup-\d{4}(?P<extension>\.[^.]*)?", re.DOTALL
)

_RUN_FORMAT = "%Y-%m-%d_%H-%M-%S"
_RUN_NAME_LENGTH = len("2026-12-25_17-29-58")


def run_time(name: str) -> datetime | None:
    """The local start time in a run folder's name, or None if it has none.

    ``2026-12-25_17-29-58`` and ``2026-12-25_17-29-58_2`` both give
    17:29:58 on 2026-12-25, in this computer's time zone.
    """
    stamp, suffix = name[:_RUN_NAME_LENGTH], name[_RUN_NAME_LENGTH:]
    if suffix and not (suffix.startswith("_") and suffix[1:].isdecimal()):
        return None
    try:
        return datetime.strptime(stamp, _RUN_FORMAT).astimezone()
    except ValueError:
        return None


def list_kept_backups(root: Path, account_id: AccountId) -> list[KeptBackup]:
    """Every file kept for ``account_id`` under ``root``, newest run first.

    Within a run, files come in the order of their place in the folder. An
    account without backups, or an id that is not a safe folder name, gives
    an empty list. Links and anything that is not a regular file are left
    out, and so are folders reached through a link.

    Raises:
        OSError: The account's backup folder exists but cannot be read.
    """
    if not is_safe_account_id(account_id):
        return []
    account_root = root / account_id
    if account_root.is_symlink() or not account_root.is_dir():
        return []
    runs = [
        entry
        for entry in os.scandir(account_root)
        if entry.is_dir(follow_symlinks=False)
    ]
    found: list[KeptBackup] = []
    for run in sorted(runs, key=_run_order, reverse=True):
        folder = Path(run.path)
        taken_at = run_time(run.name)
        found.extend(
            KeptBackup(
                account_id=account_id,
                run_folder=folder,
                path=relative,
                taken_at=taken_at,
                size=status.st_size,
                modified_at=datetime.fromtimestamp(status.st_mtime).astimezone(),
            )
            for relative, status in _files(folder)
        )
    return found


def find_safe_backups(local_folder: Path, account_id: AccountId) -> list[KeptBackup]:
    """The OneDrive client's own copies in ``local_folder``, by place.

    The whole folder is searched, so call it off the Qt thread. Links are
    not followed, and a subfolder that cannot be read is skipped (logged).
    A missing folder gives an empty list.
    """
    if local_folder.is_symlink() or not local_folder.is_dir():
        return []
    found: list[KeptBackup] = []
    for relative, status in _files(local_folder, skip_unreadable=True):
        if _SAFE_BACKUP_NAME.fullmatch(relative.name):
            found.append(
                KeptBackup(
                    account_id=account_id,
                    run_folder=local_folder,
                    path=relative,
                    taken_at=None,
                    size=status.st_size,
                    modified_at=datetime.fromtimestamp(status.st_mtime).astimezone(),
                    beside_original=True,
                )
            )
    return found


def current_file(backup: KeptBackup, local_folder: Path) -> Path | None:
    """The file now in the place ``backup`` was kept from, if there is one.

    For a file the application kept, that is its place in the folder. For
    one of OneDrive's own copies, it is the file the copy was made from:
    the name without ``-<device>-safeBackup-<nnnn>``. A device name may hold
    dashes, so the longest name that exists wins. Only a regular file
    reached without links counts.
    """
    if backup.beside_original:
        candidates = _original_names(backup.path)
    else:
        candidates = [backup.path]
    for candidate in candidates:
        if not candidate.parts or ".." in candidate.parts or candidate.is_absolute():
            continue
        path = local_folder.joinpath(*candidate.parts)
        folders = [local_folder, *_folders_between(local_folder, path)]
        if any(folder.is_symlink() for folder in folders):
            continue
        if path.is_file() and not path.is_symlink():
            return path
    return None


def _original_names(copy: PurePosixPath) -> list[PurePosixPath]:
    found = _SAFE_BACKUP_PARTS.fullmatch(copy.name)
    if found is None:
        return []
    before, extension = found["before"], found["extension"] or ""
    dashes = [i for i, character in enumerate(before) if character == "-"]
    # "<stem>-<device>": the stem ends at one of the dashes, latest first.
    return [copy.with_name(before[:i] + extension) for i in reversed(dashes) if i > 0]


def _run_order(run: os.DirEntry[str]) -> tuple[float, int, str]:
    # Named runs by their time, then their number ("..._2" is the later of
    # two that started in the same second); others by their folder's time.
    taken_at = run_time(run.name)
    if taken_at is None:
        return run.stat(follow_symlinks=False).st_mtime, 0, run.name
    suffix = run.name[_RUN_NAME_LENGTH + 1 :]
    return taken_at.timestamp(), int(suffix) if suffix else 1, run.name


def _files(
    folder: Path, *, skip_unreadable: bool = False
) -> list[tuple[PurePosixPath, os.stat_result]]:
    files: list[tuple[PurePosixPath, os.stat_result]] = []
    pending = [(folder, PurePosixPath())]
    while pending:
        directory, relative = pending.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError as error:
            if not skip_unreadable or directory == folder:
                raise
            _log.warning("Skipped a folder that cannot be read: %s", error)
            continue
        for entry in entries:
            place = relative / entry.name
            if entry.is_dir(follow_symlinks=False):
                pending.append((Path(entry.path), place))
            elif entry.is_file(follow_symlinks=False):
                try:
                    files.append((place, entry.stat(follow_symlinks=False)))
                except FileNotFoundError:
                    continue  # removed meanwhile, by a run or the user
    return sorted(files, key=lambda item: item[0].parts)


def restore_kept_backup(
    backup: KeptBackup,
    local_folder: Path,
    backup_root: Path,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> KeptBackup | None:
    """Move ``backup`` back to its place in ``local_folder``.

    A file already at that place is first moved into a new run folder under
    ``backup_root`` (as a download would), and returned as the new backup;
    None when the place was free. If the second move fails, the first is
    undone. The run folder left empty is removed.

    Raises:
        OSError: The backup is not a file kept under ``backup_root`` for
            its account, its place is outside the folder or reached through
            a link, something other than a regular file is there, or a move
            failed.
    """
    _check_kept(backup, backup_root)
    target = local_folder.joinpath(*backup.path.parts)
    _check_place(local_folder, target)
    moves: list[tuple[Path, Path]] = []
    replaced: KeptBackup | None = None
    if os.path.lexists(target):
        if target.is_symlink() or not target.is_file():
            raise OSError(f"{target} is not a regular file; nothing was moved")
        run_folder = new_backup_dir(backup_root, backup.account_id, clock())
        status = target.stat()
        replaced = KeptBackup(
            account_id=backup.account_id,
            run_folder=run_folder,
            path=backup.path,
            taken_at=run_time(run_folder.name),
            size=status.st_size,
            modified_at=datetime.fromtimestamp(status.st_mtime).astimezone(),
        )
        moves.append((target, replaced.file))
    moves.append((backup.file, target))
    move_all(moves)
    _remove_empty_folders(backup.file.parent, backup.run_folder.parent)
    return replaced


class TrashError(OSError):
    """Not every kept file could be moved to the trash."""

    def __init__(self, message: str, moved: int) -> None:
        super().__init__(message)
        self.moved = moved
        """How many were moved before the failure."""


def _move_to_trash(file: Path) -> bool:
    # PySide6's stubs promise (bool, path in trash), but 6.12 gives a bool.
    result: object = QFile.moveToTrash(str(file))
    return bool(result[0] if isinstance(result, tuple) else result)


def trash_kept_backups(
    backups: Sequence[KeptBackup],
    backup_root: Path,
    trash: Callable[[Path], bool] = _move_to_trash,
) -> int:
    """Move ``backups`` to the desktop's trash; returns how many were moved.

    Every one is checked before the first is moved, as for a restore. Run
    folders left empty are removed. Without a trash for the backups' disk,
    nothing is deleted: the failure is raised instead.

    Raises:
        OSError: One is not a file kept under ``backup_root`` for its
            account; nothing was moved.
        TrashError: One could not be moved to the trash; those before it
            were (``moved``), the rest were left.
    """
    for backup in backups:
        _check_kept(backup, backup_root)
    for moved, backup in enumerate(backups):
        if not trash(backup.file):
            raise TrashError(f"{backup.file} could not be moved to the trash", moved)
        _remove_empty_folders(backup.file.parent, backup.run_folder.parent)
    return len(backups)


def _check_kept(backup: KeptBackup, backup_root: Path) -> None:
    path = backup.path
    if (
        not path.parts
        or path.is_absolute()
        or any(part in ("", ".", "..") for part in path.parts)
    ):
        raise OSError(f"{path} is not a place inside a folder")
    if not is_safe_account_id(backup.account_id) or backup.run_folder.parent != (
        backup_root / backup.account_id
    ):
        raise OSError(f"{backup.run_folder} is not one of the account's backups")
    for folder in _folders_between(backup_root, backup.file):
        if folder.is_symlink():
            raise OSError(f"{folder} is a link; nothing was moved")
    if backup.file.is_symlink() or not backup.file.is_file():
        raise OSError(f"{backup.file} is no longer there as a file")


def _check_place(local_folder: Path, target: Path) -> None:
    if not local_folder.is_dir() or local_folder.is_symlink():
        raise OSError(f"The folder {local_folder} does not exist")
    for folder in _folders_between(local_folder, target):
        if folder.is_symlink() or (folder.exists() and not folder.is_dir()):
            raise OSError(f"{folder} is not a folder; nothing was moved")


def _folders_between(top: Path, file: Path) -> list[Path]:
    """The folders below ``top`` that lead to ``file``, ``top`` excluded."""
    relative = file.relative_to(top)
    return [
        top.joinpath(*relative.parts[:depth]) for depth in range(1, len(relative.parts))
    ]


def _remove_empty_folders(folder: Path, stop: Path) -> None:
    """Remove ``folder`` and its parents while empty, up to ``stop`` (kept)."""
    while folder != stop and stop in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent
