"""The files the application kept aside, as the backups window lists them (D37).

Two things move a local file into ``backups/<account>/<date-time>/``,
keeping its place in the folder: a Google Drive download replacing a local
file that differs (D13), and a conflict decision leaving a version out
(D32). Each run or decision has its own folder, named after its local start
time, with a numbered suffix when a name was taken (``..._2``).

This module only reads that tree. Links are never followed, so a link
placed there cannot make the window list or later restore a file from
elsewhere.
"""

import os
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.domain.models.account import is_safe_account_id

_RUN_FORMAT = "%Y-%m-%d_%H-%M-%S"
_RUN_NAME_LENGTH = len("2026-12-25_17-29-58")


@dataclass(frozen=True, slots=True)
class KeptBackup:
    """One file kept aside: where it is, and where it was in the local folder."""

    account_id: AccountId
    run_folder: Path
    """The folder of the run or decision that kept it."""
    path: PurePosixPath
    """Its place in the account's local folder, relative to the folder's root."""
    taken_at: datetime | None
    """When the run started (local time, aware), or None for a folder not
    named by the application."""
    size: int
    modified_at: datetime
    """When the file itself was last changed, before it was kept (aware)."""

    @property
    def file(self) -> Path:
        """The kept file on disk."""
        return self.run_folder.joinpath(*self.path.parts)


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


def _run_order(run: os.DirEntry[str]) -> tuple[float, int, str]:
    # Named runs by their time, then their number ("..._2" is the later of
    # two that started in the same second); others by their folder's time.
    taken_at = run_time(run.name)
    if taken_at is None:
        return run.stat(follow_symlinks=False).st_mtime, 0, run.name
    suffix = run.name[_RUN_NAME_LENGTH + 1 :]
    return taken_at.timestamp(), int(suffix) if suffix else 1, run.name


def _files(folder: Path) -> list[tuple[PurePosixPath, os.stat_result]]:
    files: list[tuple[PurePosixPath, os.stat_result]] = []
    pending = [(folder, PurePosixPath())]
    while pending:
        directory, relative = pending.pop()
        for entry in os.scandir(directory):
            place = relative / entry.name
            if entry.is_dir(follow_symlinks=False):
                pending.append((Path(entry.path), place))
            elif entry.is_file(follow_symlinks=False):
                files.append((place, entry.stat(follow_symlinks=False)))
    return sorted(files, key=lambda item: item[0].parts)
