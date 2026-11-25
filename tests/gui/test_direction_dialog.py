"""Changing the direction, consequences and confirmation first."""

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncDirection,
    SyncTarget,
)
from cloudsync_gui.presentation.dialogs import DirectionDialog
from tests.gui.test_remove_account_dialog import make_window


def profile(
    direction: SyncDirection, provider: ProviderType = ProviderType.ONEDRIVE
) -> AccountProfile:
    return AccountProfile(
        account=CloudAccount(
            id=AccountId("onedrive-dir"),
            display_name="Personal <b>",
            provider=provider,
            sync_target=SyncTarget(
                local_path=Path("/home/u/OneDrive"),
                remote_path=PurePosixPath("/"),
                direction=direction,
            ),
        ),
        created_at=datetime(2026, 11, 25, tzinfo=UTC),
    )


def open_dialog(qtbot: QtBot, account: AccountProfile) -> DirectionDialog:
    dialog = DirectionDialog(account)
    qtbot.addWidget(dialog)
    return dialog


def choose(dialog: DirectionDialog, direction: SyncDirection) -> None:
    dialog.direction_combo.setCurrentIndex(
        dialog.direction_combo.findData(direction.value)
    )


def test_starts_on_the_current_direction_with_nothing_to_change(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, profile(SyncDirection.DOWNLOAD_ONLY))
    assert dialog.selected_direction is SyncDirection.DOWNLOAD_ONLY
    assert not dialog.change_button.isEnabled()
    assert dialog.understood.isHidden()


def test_safe_change_shows_its_notice(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, profile(SyncDirection.BIDIRECTIONAL))
    choose(dialog, SyncDirection.DOWNLOAD_ONLY)
    assert "no longer be uploaded" in dialog.consequences.text()
    assert dialog.understood.isHidden()
    assert dialog.change_button.isEnabled()
    assert dialog.confirmed is False


def test_dangerous_change_needs_the_box_ticked(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, profile(SyncDirection.DOWNLOAD_ONLY))
    choose(dialog, SyncDirection.BIDIRECTIONAL)
    assert "<b>" in dialog.consequences.text()
    assert not dialog.understood.isHidden()
    assert not dialog.change_button.isEnabled()
    dialog.understood.setChecked(True)
    assert dialog.change_button.isEnabled()
    dialog.show()
    dialog.change_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.confirmed is True


def test_going_back_to_a_safe_choice_clears_the_confirmation(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, profile(SyncDirection.DOWNLOAD_ONLY))
    choose(dialog, SyncDirection.BIDIRECTIONAL)
    dialog.understood.setChecked(True)
    choose(dialog, SyncDirection.DOWNLOAD_ONLY)
    assert not dialog.understood.isChecked()
    assert dialog.confirmed is False


def test_google_change_of_access_is_announced(qtbot: QtBot) -> None:
    dialog = open_dialog(
        qtbot, profile(SyncDirection.BIDIRECTIONAL, ProviderType.GOOGLE_DRIVE)
    )
    choose(dialog, SyncDirection.DOWNLOAD_ONLY)
    assert "sign in to Google again" in dialog.consequences.text()


def test_main_window_emits_the_confirmed_change(qtbot: QtBot) -> None:
    account = profile(SyncDirection.DOWNLOAD_ONLY)
    window = make_window(qtbot, [account])

    def accept_two_way(self: DirectionDialog) -> int:
        choose(self, SyncDirection.BIDIRECTIONAL)
        self.understood.setChecked(True)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(DirectionDialog, "exec", accept_two_way),
        qtbot.waitSignal(window.direction_change_requested) as blocker,
    ):
        window.direction_action.trigger()
    assert blocker.args == [account, "bidirectional", True]


def test_cancelling_changes_nothing(qtbot: QtBot) -> None:
    window = make_window(qtbot, [profile(SyncDirection.BIDIRECTIONAL)])
    with (
        patch.object(DirectionDialog, "exec", return_value=QDialog.DialogCode.Rejected),
        qtbot.assertNotEmitted(window.direction_change_requested),
    ):
        window.direction_action.trigger()
