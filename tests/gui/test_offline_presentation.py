"""Being offline is shown as a warning, never notified as an error (D36)."""

from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import CloudAccount, SyncState, SyncStatus
from cloudsync_gui.presentation.labels import status_message
from cloudsync_gui.presentation.notifications import DesktopNotifications
from cloudsync_gui.presentation.tray import status_category
from cloudsync_gui.presentation.widgets import AccountCard
from cloudsync_gui.presentation.widgets.account_card import indicator_kind


def offline_failure(account: CloudAccount) -> SyncStatus:
    return SyncStatus(account_id=account.id, state=SyncState.STARTING).fail(
        "Google Drive could not be reached. Check the internet connection.",
        offline=True,
    )


def test_card_shows_offline_as_a_warning(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    card = AccountCard(google_account, offline_failure(google_account))
    qtbot.addWidget(card)
    assert card.state_label.text() == "Offline"
    assert indicator_kind(card.status) == "warning"
    assert not card.error_label.isHidden()  # the explanation stays visible

    running = SyncStatus(account_id=google_account.id, state=SyncState.IDLE)
    card.set_status(running)
    assert card.state_label.text() == "Up to date"
    assert indicator_kind(running) == "ok"


def test_running_offline_has_its_own_status_message(
    google_account: CloudAccount,
) -> None:
    status = SyncStatus(
        account_id=google_account.id, state=SyncState.IDLE, offline=True
    )
    assert status_message("Work", status) == (
        "'Work' cannot reach the service right now; it tries again by itself."
    )
    assert indicator_kind(status) == "warning"


def test_tray_counts_offline_as_a_warning(google_account: CloudAccount) -> None:
    assert status_category(offline_failure(google_account), False) == "warning"
    failed = SyncStatus(account_id=google_account.id, state=SyncState.STARTING).fail(
        "disk full"
    )
    assert status_category(failed, False) == "error"


def test_offline_failure_is_not_notified(
    qapp: QApplication, google_account: CloudAccount
) -> None:
    tray = QSystemTrayIcon()
    notifications = DesktopNotifications(tray, lambda _: google_account)
    with (
        patch.object(QSystemTrayIcon, "supportsMessages", return_value=True),
        patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True),
        patch.object(tray, "showMessage") as show,
    ):
        notifications.on_status(offline_failure(google_account))
        show.assert_not_called()
        # A different failure afterwards is still notified.
        notifications.on_status(
            SyncStatus(account_id=google_account.id, state=SyncState.STARTING).fail(
                "disk full"
            )
        )
        assert show.call_count == 1
