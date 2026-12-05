"""Status bar sentences, and the Synchronize Now action."""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QDialog, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import AccountId, SyncState, SyncStatus
from cloudsync_gui.presentation.dialogs import SelectAccountDialog
from cloudsync_gui.presentation.labels import status_message
from tests.gui.test_remove_account_dialog import PROFILES, make_window

WHEN = datetime(2026, 11, 25, 10, 5, tzinfo=UTC)
LOCAL = WHEN.astimezone().strftime("%H:%M")
ID = AccountId("onedrive-x")


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (SyncStatus(account_id=ID), "'Work': Stopped"),
        (SyncStatus(account_id=ID, state=SyncState.STARTING), "'Work': Starting…"),
        (SyncStatus(account_id=ID, state=SyncState.SYNCING), "'Work': Syncing…"),
        (
            SyncStatus(account_id=ID, state=SyncState.IDLE, last_sync_at=WHEN),
            f"'Work' is up to date (synchronized at {LOCAL}).",
        ),
        (
            SyncStatus(account_id=ID, last_sync_at=WHEN),
            f"'Work' was synchronized at {LOCAL}.",
        ),
        (
            SyncStatus(account_id=ID, state=SyncState.ERROR, error_message="Boom."),
            "'Work': Boom.",
        ),
    ],
)
def test_status_message(qtbot: QtBot, status: SyncStatus, expected: str) -> None:
    assert status_message("Work", status) == expected


def test_synchronize_now_emits_the_chosen_account(qtbot: QtBot) -> None:
    window = make_window(qtbot, PROFILES)

    def choose_second(self: SelectAccountDialog) -> int:
        self.account_combo.setCurrentIndex(1)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(SelectAccountDialog, "exec", choose_second),
        qtbot.waitSignal(window.sync_now_requested) as blocker,
    ):
        window.sync_now_action.trigger()
    assert blocker.args == [PROFILES[1]]


def test_synchronize_now_without_accounts(qtbot: QtBot) -> None:
    window = make_window(qtbot, [])
    with (
        patch.object(QMessageBox, "information") as information,
        qtbot.assertNotEmitted(window.sync_now_requested),
    ):
        window.sync_now_action.trigger()
    information.assert_called_once()


def test_start_synchronizing_emits_the_chosen_account(qtbot: QtBot) -> None:
    window = make_window(qtbot, PROFILES)
    with (
        patch.object(
            SelectAccountDialog, "exec", return_value=QDialog.DialogCode.Accepted
        ),
        qtbot.waitSignal(window.start_sync_requested) as blocker,
    ):
        window.start_sync_action.trigger()
    assert blocker.args == [PROFILES[0]]


def test_warning_is_not_shown_as_up_to_date(qtbot: QtBot) -> None:
    status = SyncStatus(
        account_id=AccountId("work"), warning_message="Document skipped"
    )
    assert status_message("Work", status) == "'Work': Document skipped"
