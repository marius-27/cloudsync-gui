"""Confirming the first two-way synchronization."""

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from PySide6.QtWidgets import QDialogButtonBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncTarget,
)
from cloudsync_gui.presentation.dialogs import ReconciliationDialog

PROFILE = AccountProfile(
    account=CloudAccount(
        id=AccountId("google-work"),
        display_name="Work <b>",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(
            local_path=Path("/home/u/Google Drive"),
            remote_path=PurePosixPath("/Projects"),
        ),
    ),
    created_at=datetime(2026, 11, 27, tzinfo=UTC),
)
BACKUPS = Path("/home/u/.local/share/cloudsync-gui/backups")


def open_dialog(qtbot: QtBot) -> ReconciliationDialog:
    dialog = ReconciliationDialog(PROFILE, BACKUPS)
    qtbot.addWidget(dialog)
    return dialog


def test_explains_what_happens(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    text = dialog.explanation.text()
    assert "/home/u/Google Drive" in text
    assert "/Projects" in text
    assert str(BACKUPS) in text
    assert "Nothing is deleted" in text
    assert "Work &lt;b&gt;" in text  # the name is shown, never interpreted


def test_start_needs_the_tick(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert not dialog.start_button.isEnabled()
    assert not dialog.confirmed
    dialog.understood.setChecked(True)
    assert dialog.start_button.isEnabled()
    assert dialog.confirmed


def test_cancel_is_the_default(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    buttons = dialog.findChild(QDialogButtonBox)
    assert buttons is not None
    cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
    assert cancel.isDefault()
    assert not dialog.start_button.autoDefault()


ONEDRIVE_PROFILE = AccountProfile(
    account=CloudAccount(
        id=AccountId("onedrive-personal"),
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(
            local_path=Path("/home/u/OneDrive"), remote_path=PurePosixPath("/")
        ),
    ),
    created_at=datetime(2026, 11, 28, tzinfo=UTC),
)


def test_onedrive_explains_its_own_merge(qtbot: QtBot) -> None:
    dialog = ReconciliationDialog(ONEDRIVE_PROFILE, BACKUPS)
    qtbot.addWidget(dialog)
    text = dialog.explanation.text()
    assert "/home/u/OneDrive" in text
    assert "every file in this folder is uploaded" in text
    assert "Nothing is deleted" in text
    assert "safeBackup" in text  # what the client does with differing files
    assert str(BACKUPS) not in text  # rclone's backups play no part
    assert "Google" not in text
    assert "merged" in dialog.understood.text()
    assert not dialog.start_button.isEnabled()
