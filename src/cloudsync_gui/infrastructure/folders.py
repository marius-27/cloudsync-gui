"""Checking a local folder on this computer before it is synchronized.

The same check is made when an account is configured and before each of
its runs: the accounts file can be edited by hand, and a folder can be
deleted, renamed or made read-only at any time.
"""

import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from cloudsync_gui.domain.models import (
    CloudAccount,
    FolderIssue,
    FolderProblem,
    FolderRules,
    SyncDirection,
    paths_overlap,
)
from cloudsync_gui.infrastructure.locations import private_data_roots
from cloudsync_gui.infrastructure.mounts import MountFinder, mount_point_of

SECRET_FOLDERS = (".ssh", ".gnupg", ".pki")
"""Keys kept in the home folder outside the XDG directories."""


def standard_folder_rules() -> FolderRules:
    """The rules for this user, with symbolic links resolved."""
    home = Path.home().resolve()
    protected = (
        *private_data_roots(),
        *(home / name for name in SECRET_FOLDERS),
    )
    return FolderRules.standard(
        home=home, protected=tuple(path.resolve() for path in protected)
    )


def check_sync_folder(
    folder: Path,
    direction: SyncDirection,
    rules: FolderRules,
    *,
    others: Iterable[tuple[str, Path]] = (),
    may_be_missing: bool = False,
    expected_mount: Path | None = None,
    find_mount: MountFinder = mount_point_of,
) -> FolderProblem | None:
    """Why ``folder`` cannot be synchronized in ``direction``, if it can't.

    ``others`` are the other accounts' names and folders. A missing folder
    is accepted with ``may_be_missing`` (an account being configured; the
    folder is created when it is saved) if it can be created.
    ``expected_mount`` is where the folder's drive was mounted when the
    account was added: if the folder is on another filesystem now, that
    drive is not mounted.
    """
    if not folder.is_absolute():
        return FolderProblem(FolderIssue.NOT_ABSOLUTE)
    real = folder.resolve()
    issue = rules.location_issue(real)
    if issue is not None:
        return FolderProblem(issue)
    for name, other in others:
        if paths_overlap(real, other.resolve()):
            return FolderProblem(FolderIssue.SHARED_WITH_ACCOUNT, name)
    if expected_mount is not None and find_mount(real) != expected_mount:
        # Before "missing": a folder gone with its drive is not deleted.
        return FolderProblem(FolderIssue.DRIVE_NOT_MOUNTED, mount_point=expected_mount)

    if real.exists() and not real.is_dir():
        return FolderProblem(FolderIssue.IS_A_FILE)
    if not real.exists():
        if not may_be_missing:
            return FolderProblem(FolderIssue.MISSING)
        parent = _nearest_existing(real)
        if not parent.is_dir() or not os.access(parent, os.W_OK | os.X_OK):
            return FolderProblem(FolderIssue.NOT_WRITABLE)
        return None

    if not os.access(real, os.R_OK | os.X_OK):
        return FolderProblem(FolderIssue.NOT_READABLE)
    if direction is not SyncDirection.UPLOAD_ONLY and not os.access(
        real, os.W_OK | os.X_OK
    ):
        return FolderProblem(FolderIssue.NOT_WRITABLE)
    return None


def account_folder_problem(
    account: CloudAccount,
    accounts: Iterable[CloudAccount],
    rules: FolderRules,
    *,
    find_mount: MountFinder = mount_point_of,
) -> FolderProblem | None:
    """Why ``account``'s folder cannot be synchronized now, checked before
    every run (FR-07).

    The other saved ``accounts`` are checked too (D30): their folders must
    not share files with this one, even when they are not running, as the
    accounts file may have been edited by hand or a symbolic link changed
    since the account was added.
    """
    target = account.sync_target
    return check_sync_folder(
        target.local_path,
        target.direction,
        rules,
        others=[
            (other.display_name, other.sync_target.local_path)
            for other in accounts
            if other.id != account.id
        ],
        expected_mount=target.mount_point,
        find_mount=find_mount,
    )


def overlapping_accounts(
    accounts: Sequence[CloudAccount],
) -> list[tuple[CloudAccount, CloudAccount]]:
    """Every pair of accounts whose folders share files (D30), with symbolic
    links resolved; such accounts are refused before every run."""
    resolved = [
        (account, account.sync_target.local_path.resolve()) for account in accounts
    ]
    return [
        (first, second)
        for index, (first, first_path) in enumerate(resolved)
        for second, second_path in resolved[index + 1 :]
        if paths_overlap(first_path, second_path)
    ]


def _nearest_existing(path: Path) -> Path:
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return Path(path.anchor)


def holds_files(folder: Path, *, ignored: frozenset[str] = frozenset()) -> bool:
    """Whether ``folder`` holds at least one file, in any subfolder.

    Stops at the first one found. Empty subfolders do not count; symbolic
    links count as files (they are entries the user made) and are not
    followed. Files named in ``ignored`` at the top level are not the
    user's (e.g. a synchronization's check file). A subfolder that cannot
    be read counts as holding files, so a doubt never makes a folder look
    emptied.
    """
    pending = [folder]
    while pending:
        current = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                    elif current != folder or entry.name not in ignored:
                        return True
        except OSError:
            return True
    return False
