"""Choosing an account's deletion limit."""

from unittest.mock import patch

from PySide6.QtWidgets import QDialog, QLabel
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import ProviderType, SyncDirection
from cloudsync_gui.presentation.dialogs import DeletionLimitDialog
from tests.gui.test_direction_dialog import profile
from tests.gui.test_remove_account_dialog import make_window


def test_onedrive_counts_items_in_a_deleted_folder(qtbot: QtBot) -> None:
    dialog = DeletionLimitDialog(profile(SyncDirection.BIDIRECTIONAL))
    qtbot.addWidget(dialog)
    assert dialog.limit.value() == 100  # D21
    assert (dialog.limit.minimum(), dialog.limit.maximum()) == (1, 100_000)
    assert dialog.limit.suffix() == " item(s)"  # the catalogues agree it


def explanation(dialog: DeletionLimitDialog) -> str:
    return " ".join(label.text() for label in dialog.findChildren(QLabel))


def test_onedrive_explains_what_is_counted(qtbot: QtBot) -> None:
    dialog = DeletionLimitDialog(profile(SyncDirection.BIDIRECTIONAL))
    qtbot.addWidget(dialog)
    text = explanation(dialog)
    assert "Files deleted one by one are not counted" in text
    assert "Default: 100" in text


def test_google_counts_a_share_of_the_files(qtbot: QtBot) -> None:
    account = profile(SyncDirection.BIDIRECTIONAL, ProviderType.GOOGLE_DRIVE)
    dialog = DeletionLimitDialog(account.with_deletion_limit(30))
    qtbot.addWidget(dialog)
    assert dialog.limit.value() == 30
    assert (dialog.limit.minimum(), dialog.limit.maximum()) == (1, 100)
    assert dialog.limit.suffix() == " %"
    assert "Default: 50 %" in explanation(dialog)
    assert "one direction only" not in explanation(dialog)


def test_one_way_google_accounts_are_told_it_does_not_apply_yet(
    qtbot: QtBot,
) -> None:
    account = profile(SyncDirection.DOWNLOAD_ONLY, ProviderType.GOOGLE_DRIVE)
    dialog = DeletionLimitDialog(account)
    qtbot.addWidget(dialog)
    assert "never deletes anything" in explanation(dialog)


def test_main_window_emits_a_changed_limit(qtbot: QtBot) -> None:
    account = profile(SyncDirection.BIDIRECTIONAL)
    window = make_window(qtbot, [account])

    def choose(self: DeletionLimitDialog) -> int:
        self.limit.setValue(250)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(DeletionLimitDialog, "exec", choose),
        qtbot.waitSignal(window.deletion_limit_change_requested) as blocker,
    ):
        window.deletion_limit_action.trigger()
    assert blocker.args == [account, 250]


def test_an_unchanged_limit_emits_nothing(qtbot: QtBot) -> None:
    window = make_window(qtbot, [profile(SyncDirection.BIDIRECTIONAL)])
    with (
        patch.object(
            DeletionLimitDialog, "exec", return_value=QDialog.DialogCode.Accepted
        ),
        qtbot.assertNotEmitted(window.deletion_limit_change_requested),
    ):
        window.deletion_limit_action.trigger()
