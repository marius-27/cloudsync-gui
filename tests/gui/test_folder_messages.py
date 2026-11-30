"""Every reason a folder is refused has a clear message."""

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from cloudsync_gui.domain.models import FolderIssue
from cloudsync_gui.presentation.labels import folder_issue_message


@pytest.mark.parametrize("issue", list(FolderIssue))
def test_every_issue_has_a_message(qapp: QApplication, issue: FolderIssue) -> None:
    message = folder_issue_message(
        issue, Path("/media/usb/Drive"), "Work", Path("/media/usb")
    )
    assert message
    assert "{" not in message


def test_the_missing_drive_is_named(qapp: QApplication) -> None:
    message = folder_issue_message(
        FolderIssue.DRIVE_NOT_MOUNTED,
        Path("/media/usb/Drive"),
        mount_point=Path("/media/usb"),
    )
    assert "/media/usb/Drive" in message
    assert "it was at /media/usb" in message
    assert "Nothing was synchronized" in message
