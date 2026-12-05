"""Confirming a run past the deletion limit (D23)."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtWidgets import QDialogButtonBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncTarget,
)
from cloudsync_gui.presentation.dialogs import DeletionPastLimitDialog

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
    created_at=datetime(2026, 11, 30, tzinfo=UTC),
)
BACKUPS = Path("/home/u/.local/share/cloudsync-gui/backups")
REASON = "5 of 7 files disappeared in Google Drive, more than 50% <i>"


def open_dialog(
    qtbot: QtBot, profile: AccountProfile = PROFILE
) -> DeletionPastLimitDialog:
    dialog = DeletionPastLimitDialog(profile, REASON, BACKUPS)
    qtbot.addWidget(dialog)
    return dialog


def test_explains_why_and_where_deleted_files_go(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    text = dialog.explanation.text()
    assert "Work &lt;b&gt;" in text  # shown, never interpreted
    assert "more than 50% &lt;i&gt;" in text
    assert str(BACKUPS) in text
    assert "trash" in text
    assert "stop at the limit again" in text


def test_onedrive_names_its_recycle_bin_and_the_desktop_trash(qtbot: QtBot) -> None:
    profile = replace(
        PROFILE, account=replace(PROFILE.account, provider=ProviderType.ONEDRIVE)
    )
    dialog = open_dialog(qtbot, profile)
    text = dialog.explanation.text()
    assert "OneDrive recycle bin" in text
    assert "desktop's trash" in text
    assert str(BACKUPS) not in text


def test_deleting_needs_the_tick(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    states = []
    for ticked in (False, True, False):
        dialog.understood.setChecked(ticked)
        states.append((dialog.delete_button.isEnabled(), dialog.confirmed))
    assert states == [(False, False), (True, True), (False, False)]


@pytest.mark.parametrize("ticked", [False, True])
def test_cancel_is_the_default(qtbot: QtBot, ticked: bool) -> None:
    dialog = open_dialog(qtbot)
    dialog.understood.setChecked(ticked)
    buttons = dialog.findChild(QDialogButtonBox)
    assert buttons is not None
    assert buttons.button(QDialogButtonBox.StandardButton.Cancel).isDefault()
    assert not dialog.delete_button.isDefault()
