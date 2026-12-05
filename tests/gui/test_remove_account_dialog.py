"""Confirming the removal of an account."""

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMenu, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncTarget,
)
from cloudsync_gui.presentation.dialogs import RemoveAccountDialog, SelectAccountDialog
from cloudsync_gui.presentation.views import MainWindow

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)
MICROSOFT_URL = "https://account.live.com/consent/Manage"


def profile(name: str, provider: ProviderType, folder: str) -> AccountProfile:
    return AccountProfile(
        account=CloudAccount(
            id=AccountId(f"{provider}-{name.lower()}"),
            display_name=name,
            provider=provider,
            sync_target=SyncTarget(
                local_path=Path(folder), remote_path=PurePosixPath("/")
            ),
        ),
        created_at=NOW,
    )


PROFILES = [
    profile("Personal", ProviderType.ONEDRIVE, "/home/u/OneDrive"),
    profile("Work", ProviderType.GOOGLE_DRIVE, "/home/u/GoogleDrive"),
]


def can_revoke(provider: ProviderType) -> bool:
    return provider is ProviderType.GOOGLE_DRIVE


@pytest.fixture
def dialog(qtbot: QtBot) -> RemoveAccountDialog:
    dialog = RemoveAccountDialog(
        PROFILES,
        can_revoke=can_revoke,
        manage_access_urls={ProviderType.ONEDRIVE: MICROSOFT_URL},
    )
    qtbot.addWidget(dialog)
    return dialog


def test_says_files_are_kept(dialog: RemoveAccountDialog) -> None:
    text = dialog.explanation.text()
    assert "No file is deleted" in text
    assert "/home/u/OneDrive" in text
    assert "stays online" in text


def test_onedrive_shows_manual_access_link(dialog: RemoveAccountDialog) -> None:
    assert dialog.revoke_check.isHidden()
    assert not dialog.manual_access.isHidden()
    assert MICROSOFT_URL in dialog.manual_access.text()
    assert dialog.revoke_access is False


def test_google_offers_revocation_checked_by_default(
    dialog: RemoveAccountDialog,
) -> None:
    dialog.account_combo.setCurrentIndex(1)
    assert dialog.selected_profile is PROFILES[1]
    assert not dialog.revoke_check.isHidden()
    assert dialog.manual_access.isHidden()
    assert dialog.revoke_access is True
    dialog.revoke_check.setChecked(False)
    assert dialog.revoke_access is False


def test_choice_survives_closing_the_dialog(dialog: RemoveAccountDialog) -> None:
    dialog.account_combo.setCurrentIndex(1)
    dialog.show()
    dialog.remove_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.revoke_access is True


def test_cancel_is_the_default_button(dialog: RemoveAccountDialog) -> None:
    box = dialog.findChild(QDialogButtonBox)
    assert box is not None
    cancel = box.button(QDialogButtonBox.StandardButton.Cancel)
    assert cancel.isDefault()
    assert not dialog.remove_button.isDefault()


def test_empty_list_is_refused(qtbot: QtBot) -> None:
    with pytest.raises(ValueError):
        RemoveAccountDialog([], can_revoke=can_revoke, manage_access_urls={})


# --- from the main window ----------------------------------------------------


def make_window(qtbot: QtBot, profiles: list[AccountProfile]) -> MainWindow:
    window = MainWindow(list_accounts=lambda: profiles, can_revoke=can_revoke)
    qtbot.addWidget(window)
    return window


def test_confirming_emits_the_request(qtbot: QtBot) -> None:
    window = make_window(qtbot, PROFILES)
    file_menu = window.menuBar().actions()[0].menu()
    assert isinstance(file_menu, QMenu)
    assert window.remove_account_action in file_menu.actions()

    def choose_google(self: RemoveAccountDialog) -> int:
        self.account_combo.setCurrentIndex(1)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(RemoveAccountDialog, "exec", choose_google),
        qtbot.waitSignal(window.account_removal_requested) as blocker,
    ):
        window.remove_account_action.trigger()
    assert blocker.args == [PROFILES[1], True]


def test_cancelling_removes_nothing(qtbot: QtBot) -> None:
    window = make_window(qtbot, PROFILES)
    with (
        patch.object(
            RemoveAccountDialog, "exec", return_value=QDialog.DialogCode.Rejected
        ),
        qtbot.assertNotEmitted(window.account_removal_requested),
    ):
        window.remove_account_action.trigger()


def test_without_accounts_explains_and_emits_nothing(qtbot: QtBot) -> None:
    window = make_window(qtbot, [])
    with (
        patch.object(QMessageBox, "information") as information,
        qtbot.assertNotEmitted(window.account_removal_requested),
    ):
        window.remove_account_action.trigger()
    information.assert_called_once()


# --- signing in again ------------------------------------------------------------


def test_sign_in_again_emits_the_chosen_account(qtbot: QtBot) -> None:
    window = make_window(qtbot, PROFILES)

    def choose_second(self: SelectAccountDialog) -> int:
        self.account_combo.setCurrentIndex(1)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(SelectAccountDialog, "exec", choose_second),
        qtbot.waitSignal(window.reauthentication_requested) as blocker,
    ):
        window.sign_in_again_action.trigger()
    assert blocker.args == [PROFILES[1]]


def test_sign_in_again_cancelled_or_without_accounts(qtbot: QtBot) -> None:
    window = make_window(qtbot, PROFILES)
    with (
        patch.object(
            SelectAccountDialog, "exec", return_value=QDialog.DialogCode.Rejected
        ),
        qtbot.assertNotEmitted(window.reauthentication_requested),
    ):
        window.sign_in_again_action.trigger()

    empty = make_window(qtbot, [])
    with (
        patch.object(QMessageBox, "information") as information,
        qtbot.assertNotEmitted(empty.reauthentication_requested),
    ):
        empty.sign_in_again_action.trigger()
    information.assert_called_once()


def test_select_account_dialog(qtbot: QtBot) -> None:
    dialog = SelectAccountDialog(PROFILES, title="T", prompt="Choose", action="Sign In")
    qtbot.addWidget(dialog)
    assert dialog.account_combo.count() == 2
    assert dialog.selected_profile is PROFILES[0]
    assert dialog.action_button.text() == "Sign In"
    with pytest.raises(ValueError):
        SelectAccountDialog([], title="T", prompt="P", action="A")
