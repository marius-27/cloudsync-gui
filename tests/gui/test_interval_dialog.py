"""Choosing the synchronization interval."""

from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import ProviderType, SyncDirection
from cloudsync_gui.presentation.dialogs import AccountWizard, IntervalDialog
from tests.gui.test_direction_dialog import profile
from tests.gui.test_remove_account_dialog import make_window


def test_dialog_offers_the_services_range(qtbot: QtBot) -> None:
    dialog = IntervalDialog(profile(SyncDirection.BIDIRECTIONAL).with_interval(1800))
    qtbot.addWidget(dialog)
    assert dialog.minutes.minimum() == 5
    assert dialog.minutes.maximum() == 24 * 60
    assert dialog.minutes.value() == 30
    dialog.minutes.setValue(1)  # clamped by the box
    assert dialog.seconds == 300


def test_wizard_asks_for_the_interval(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = AccountWizard(ProviderType.ONEDRIVE, home=tmp_path)
    qtbot.addWidget(wizard)
    assert wizard.details_page.interval_spin.value() == 5
    wizard.details_page.interval_spin.setValue(15)
    created = wizard.profile()
    assert created is not None
    assert created.account.sync_target.interval_seconds == 900


def test_main_window_emits_a_changed_interval(qtbot: QtBot) -> None:
    account = profile(SyncDirection.BIDIRECTIONAL)
    window = make_window(qtbot, [account])

    def choose_ten(self: IntervalDialog) -> int:
        self.minutes.setValue(10)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(IntervalDialog, "exec", choose_ten),
        qtbot.waitSignal(window.interval_change_requested) as blocker,
    ):
        window.interval_action.trigger()
    assert blocker.args == [account, 600]


def test_unchanged_interval_emits_nothing(qtbot: QtBot) -> None:
    window = make_window(qtbot, [profile(SyncDirection.BIDIRECTIONAL)])
    with (
        patch.object(IntervalDialog, "exec", return_value=QDialog.DialogCode.Accepted),
        qtbot.assertNotEmitted(window.interval_change_requested),
    ):
        window.interval_action.trigger()
