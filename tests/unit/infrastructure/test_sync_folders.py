"""Checking a real local folder before it is synchronized."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import FolderIssue, FolderRules, SyncDirection
from cloudsync_gui.infrastructure.folders import (
    check_sync_folder,
    standard_folder_rules,
)

TWO_WAY = SyncDirection.BIDIRECTIONAL
UPLOAD = SyncDirection.UPLOAD_ONLY
DOWNLOAD = SyncDirection.DOWNLOAD_ONLY

pytestmark = pytest.mark.skipif(
    os.geteuid() == 0, reason="root may read and write anything"
)


@pytest.fixture
def rules(tmp_path: Path) -> FolderRules:
    """This user's rules, with tmp_path playing the part of the home."""
    return FolderRules(protected=((tmp_path / ".config").resolve(),), home=tmp_path)


def issue(problem: object) -> FolderIssue | None:
    return getattr(problem, "issue", None)


@pytest.fixture
def locked(tmp_path: Path) -> Iterator[Path]:
    """A folder that can be read but not written in."""
    folder = tmp_path / "ReadOnly"
    folder.mkdir()
    folder.chmod(0o500)
    yield folder
    folder.chmod(0o700)


def test_an_ordinary_folder_is_fine(tmp_path: Path, rules: FolderRules) -> None:
    (tmp_path / "Drive").mkdir()
    assert check_sync_folder(tmp_path / "Drive", TWO_WAY, rules) is None


def test_a_missing_folder_is_refused_before_a_run(
    tmp_path: Path, rules: FolderRules
) -> None:
    for direction in SyncDirection:
        problem = check_sync_folder(tmp_path / "Gone", direction, rules)
        assert issue(problem) is FolderIssue.MISSING


def test_a_new_account_may_name_a_folder_still_to_create(
    tmp_path: Path, rules: FolderRules
) -> None:
    folder = tmp_path / "New" / "Drive"
    assert check_sync_folder(folder, TWO_WAY, rules, may_be_missing=True) is None


def test_a_folder_that_cannot_be_created_is_refused(
    locked: Path, rules: FolderRules
) -> None:
    problem = check_sync_folder(locked / "Drive", TWO_WAY, rules, may_be_missing=True)
    assert issue(problem) is FolderIssue.NOT_WRITABLE


def test_a_file_is_not_a_folder(tmp_path: Path, rules: FolderRules) -> None:
    (tmp_path / "notes.txt").write_text("x")
    problem = check_sync_folder(tmp_path / "notes.txt", UPLOAD, rules)
    assert issue(problem) is FolderIssue.IS_A_FILE


def test_downloading_needs_the_right_to_write(locked: Path, rules: FolderRules) -> None:
    for direction in (TWO_WAY, DOWNLOAD):
        problem = check_sync_folder(locked, direction, rules)
        assert issue(problem) is FolderIssue.NOT_WRITABLE
    assert check_sync_folder(locked, UPLOAD, rules) is None  # only read


def test_an_unreadable_folder_is_refused(tmp_path: Path, rules: FolderRules) -> None:
    folder = tmp_path / "Closed"
    folder.mkdir()
    folder.chmod(0o000)
    try:
        problem = check_sync_folder(folder, UPLOAD, rules)
    finally:
        folder.chmod(0o700)
    assert issue(problem) is FolderIssue.NOT_READABLE


def test_a_link_to_private_data_is_caught(tmp_path: Path, rules: FolderRules) -> None:
    (tmp_path / ".config" / "rclone").mkdir(parents=True)
    (tmp_path / "Innocent").symlink_to(tmp_path / ".config" / "rclone")
    problem = check_sync_folder(tmp_path / "Innocent", UPLOAD, rules)
    assert issue(problem) is FolderIssue.PRIVATE_DATA


@pytest.mark.parametrize("chosen", ["Drive", "Drive/Team", "."])
def test_another_accounts_files_are_never_shared(
    tmp_path: Path, rules: FolderRules, chosen: str
) -> None:
    (tmp_path / "Drive" / "Team").mkdir(parents=True)
    rules = FolderRules()  # tmp_path itself would be the home folder
    problem = check_sync_folder(
        tmp_path / chosen,
        TWO_WAY,
        rules,
        others=[("Work", tmp_path / "Drive")],
    )
    assert problem is not None
    assert problem.issue is FolderIssue.SHARED_WITH_ACCOUNT
    assert problem.other_account == "Work"


def test_a_link_to_another_accounts_folder_is_caught(
    tmp_path: Path, rules: FolderRules
) -> None:
    (tmp_path / "Drive").mkdir()
    (tmp_path / "Shortcut").symlink_to(tmp_path / "Drive")
    problem = check_sync_folder(
        tmp_path / "Shortcut", TWO_WAY, rules, others=[("Work", tmp_path / "Drive")]
    )
    assert issue(problem) is FolderIssue.SHARED_WITH_ACCOUNT


def test_another_account_saved_through_a_link_is_caught(
    tmp_path: Path, rules: FolderRules
) -> None:
    (tmp_path / "Drive" / "Team").mkdir(parents=True)
    (tmp_path / "Shortcut").symlink_to(tmp_path / "Drive")
    problem = check_sync_folder(
        tmp_path / "Drive" / "Team",
        TWO_WAY,
        rules,
        others=[("Work", tmp_path / "Shortcut")],
    )
    assert issue(problem) is FolderIssue.SHARED_WITH_ACCOUNT


def test_folders_side_by_side_are_fine(tmp_path: Path, rules: FolderRules) -> None:
    (tmp_path / "Drive 2").mkdir()
    problem = check_sync_folder(
        tmp_path / "Drive 2", TWO_WAY, rules, others=[("Work", tmp_path / "Drive")]
    )
    assert problem is None


def test_the_standard_rules_protect_this_users_keys() -> None:
    rules = standard_folder_rules()
    home = Path.home().resolve()
    assert rules.home == home
    assert rules.location_issue(home / ".ssh") is FolderIssue.PRIVATE_DATA
    assert rules.location_issue(home / ".gnupg" / "x") is FolderIssue.PRIVATE_DATA
    assert rules.location_issue(home / ".config") is FolderIssue.PRIVATE_DATA
    assert rules.location_issue(Path("/usr")) is FolderIssue.SYSTEM_FOLDER
    assert rules.location_issue(home / "Drive") is None


def test_a_drive_still_mounted_is_fine(tmp_path: Path, rules: FolderRules) -> None:
    (tmp_path / "Drive").mkdir()
    problem = check_sync_folder(
        tmp_path / "Drive",
        TWO_WAY,
        rules,
        expected_mount=Path("/media/usb"),
        find_mount=lambda _: Path("/media/usb"),
    )
    assert problem is None


def test_an_empty_mount_point_left_behind_is_caught(
    tmp_path: Path, rules: FolderRules
) -> None:
    """The folder is there (the empty mount point) but its drive is not."""
    (tmp_path / "Drive").mkdir()
    problem = check_sync_folder(
        tmp_path / "Drive",
        TWO_WAY,
        rules,
        expected_mount=tmp_path / "Drive",
        find_mount=lambda _: Path("/"),
    )
    assert problem is not None
    assert problem.issue is FolderIssue.DRIVE_NOT_MOUNTED
    assert problem.mount_point == tmp_path / "Drive"


def test_a_folder_gone_with_its_drive_is_not_called_deleted(
    tmp_path: Path, rules: FolderRules
) -> None:
    problem = check_sync_folder(
        tmp_path / "Gone",
        DOWNLOAD,
        rules,
        expected_mount=Path("/media/usb"),
        find_mount=lambda _: Path("/"),
    )
    assert issue(problem) is FolderIssue.DRIVE_NOT_MOUNTED


def test_accounts_without_a_recorded_drive_are_not_checked(
    tmp_path: Path, rules: FolderRules
) -> None:
    (tmp_path / "Drive").mkdir()

    def never(_: Path) -> Path:
        raise AssertionError("not asked")

    assert (
        check_sync_folder(tmp_path / "Drive", TWO_WAY, rules, find_mount=never) is None
    )


def test_a_link_to_a_folder_on_a_drive_is_checked_on_that_drive(
    tmp_path: Path, rules: FolderRules
) -> None:
    drive = tmp_path / "media" / "usb"
    (drive / "Drive").mkdir(parents=True)
    (tmp_path / "Shortcut").symlink_to(drive / "Drive")

    def find_mount(path: Path) -> Path:
        return drive if path.is_relative_to(drive) else Path("/")

    problem = check_sync_folder(
        tmp_path / "Shortcut",
        TWO_WAY,
        rules,
        expected_mount=drive,
        find_mount=find_mount,
    )
    assert problem is None
