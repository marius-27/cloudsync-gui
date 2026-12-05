"""Where downloads keep the local files they replace, and how they come back.

A download (``rclone copy`` with ``--backup-dir``) moves a local file that
differs from the online one into the run's backup folder before writing the
new version (decision D13). The folders live in the user's data directory,
not with the account's state, so disconnecting an account never deletes
them: they hold the user's own files.
"""

import logging
import os
import shutil
from datetime import datetime
from pathlib import Path

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.infrastructure.locations import APPLICATION_DIRECTORY_NAME
from cloudsync_gui.infrastructure.permissions import make_private_directory

_log = logging.getLogger(__name__)

BACKUPS_DIRECTORY_NAME = "backups"


def default_backup_root() -> Path:
    """``$XDG_DATA_HOME/cloudsync-gui/backups``, usually ``~/.local/share/...``."""
    variable = os.environ.get("XDG_DATA_HOME")
    base = (
        Path(variable)
        if variable and Path(variable).is_absolute()
        else Path.home() / ".local" / "share"
    )
    return base / APPLICATION_DIRECTORY_NAME / BACKUPS_DIRECTORY_NAME


def new_backup_dir(root: Path, account_id: AccountId, at: datetime) -> Path:
    """A folder for one run's backups, named after its local start time.

    The account's folder is created private (0700), since the backups are
    the user's files; the run's own folder is left to rclone, which only
    creates it when it actually replaces something. A name already taken
    gets a numbered suffix, so two runs never share a folder.

    Raises:
        OSError: The account's backup folder cannot be created safely.
    """
    account_root = root / account_id
    make_private_directory(account_root, private_from=root)
    name = at.astimezone().strftime("%Y-%m-%d_%H-%M-%S")
    candidate = account_root / name
    number = 2
    while os.path.lexists(candidate):
        candidate = account_root / f"{name}_{number}"
        number += 1
    return candidate


def restore_interrupted(backup_dir: Path, local_folder: Path) -> list[Path]:
    """Put back the files a run moved away but never replaced.

    rclone moves the old local version into the backup folder *before* the
    new one arrives; a run that is stopped or fails in between leaves the
    file only in the backup. Every backed-up file whose place in
    ``local_folder`` is still empty is moved back. Nothing that exists
    locally is ever overwritten. Returns the restored local paths.

    Raises:
        OSError: A file could not be moved back; those before it were.
    """
    if not backup_dir.is_dir():
        return []
    restored: list[Path] = []
    for source in sorted(backup_dir.rglob("*")):
        if source.is_symlink() or not source.is_file():
            continue
        target = local_folder / source.relative_to(backup_dir)
        if os.path.lexists(target):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(source, target)
        restored.append(target)
    _remove_empty_directories(backup_dir)
    if restored:
        _log.info(
            "Restored %d local file(s) from the interrupted run's backup",
            len(restored),
        )
    return restored


def _remove_empty_directories(root: Path) -> None:
    for directory in sorted(
        (path for path in root.rglob("*") if path.is_dir() and not path.is_symlink()),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        if not any(directory.iterdir()):
            directory.rmdir()
    if not any(root.iterdir()):
        root.rmdir()
