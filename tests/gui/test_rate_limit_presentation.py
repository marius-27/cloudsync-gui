"""Being slowed down by the service is a warning, never notified (D36)."""

from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import CloudAccount, SyncState, SyncStatus
from cloudsync_gui.presentation.labels import status_message
from cloudsync_gui.presentation.notifications import DesktopNotifications
from cloudsync_gui.presentation.tray import status_category
from cloudsync_gui.presentation.widgets import AccountCard
from cloudsync_gui.presentation.widgets.account_card import indicator_kind


def refused(account: CloudAccount) -> SyncStatus:
    return SyncStatus(account_id=account.id, state=SyncState.STARTING).fail(
        "Google Drive is refusing requests from this account for a while.",
        rate_limited=True,
    )


def test_card_shows_a_slowed_down_account(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    card = AccountCard(google_account, refused(google_account))
    qtbot.addWidget(card)
    assert card.state_label.text() == "Slowed down"
    assert indicator_kind(card.status) == "warning"
    assert not card.error_label.isHidden()


def test_running_slowed_down_has_its_own_status_message(
    google_account: CloudAccount,
) -> None:
    status = SyncStatus(
        account_id=google_account.id, state=SyncState.SYNCING, rate_limited=True
    )
    assert status_message("Work", status) == (
        "'Work' is being slowed down by the service; it goes on by itself."
    )
    assert status_category(status, False) == "warning"
    assert status_category(refused(google_account), False) == "warning"


def test_refused_run_is_not_notified(
    qapp: QApplication, google_account: CloudAccount
) -> None:
    tray = QSystemTrayIcon()
    notifications = DesktopNotifications(tray, lambda _: google_account)
    with (
        patch.object(QSystemTrayIcon, "supportsMessages", return_value=True),
        patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True),
        patch.object(tray, "showMessage") as show,
    ):
        notifications.on_status(refused(google_account))
        show.assert_not_called()
