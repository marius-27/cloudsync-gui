"""Places a synchronized folder must keep away from (pure path rules)."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import FolderIssue, FolderRules

HOME = Path("/home/u")
RULES = FolderRules.standard(
    home=HOME, protected=(HOME / ".config", HOME / ".local" / "share", HOME / ".ssh")
)


@pytest.mark.parametrize(
    ("folder", "issue"),
    [
        ("/home/u/Drive", None),
        ("/home/u/Documents/Work", None),
        ("/home/u/.config", FolderIssue.PRIVATE_DATA),
        ("/home/u/.config/rclone", FolderIssue.PRIVATE_DATA),
        ("/home/u/.ssh", FolderIssue.PRIVATE_DATA),
        ("/home/u", FolderIssue.PRIVATE_DATA),  # it holds ~/.config
        ("/", FolderIssue.PRIVATE_DATA),
        ("/usr/share/docs", FolderIssue.SYSTEM_FOLDER),
        ("/etc", FolderIssue.SYSTEM_FOLDER),
        ("/proc/1", FolderIssue.SYSTEM_FOLDER),
        ("/run/user/1000", FolderIssue.SYSTEM_FOLDER),
        ("/root/Drive", FolderIssue.SYSTEM_FOLDER),
        ("/tmp/Drive", FolderIssue.TEMPORARY_FOLDER),
        ("/var/tmp/Drive", FolderIssue.TEMPORARY_FOLDER),
        ("/run/media/u/USB/Drive", None),  # a drive, though inside /run
        ("/media/USB", None),
        ("/mnt/data/Drive", None),
        ("/srv/shared", None),
        ("/data/Drive", None),
        ("relative/Drive", FolderIssue.NOT_ABSOLUTE),
    ],
)
def test_where_a_folder_may_be(folder: str, issue: FolderIssue | None) -> None:
    assert RULES.location_issue(Path(folder)) is issue


def test_the_home_folder_itself_is_refused_even_without_private_data() -> None:
    rules = FolderRules.standard(home=HOME, protected=())
    assert rules.location_issue(HOME) is FolderIssue.HOME_FOLDER


def test_a_home_folder_inside_var_is_allowed() -> None:
    """Some systems (e.g. Fedora Silverblue) keep homes in /var/home."""
    rules = FolderRules.standard(home=Path("/var/home/u"), protected=())
    assert rules.location_issue(Path("/var/home/u/Drive")) is None
    assert rules.location_issue(Path("/var/lib/Drive")) is FolderIssue.SYSTEM_FOLDER


def test_the_whole_disk_is_refused() -> None:
    rules = FolderRules.standard(home=HOME, protected=())
    assert rules.location_issue(Path("/")) is FolderIssue.SYSTEM_FOLDER


def test_empty_rules_allow_every_absolute_folder() -> None:
    assert FolderRules().location_issue(Path("/tmp/x")) is None
    assert FolderRules().location_issue(Path("/")) is None
