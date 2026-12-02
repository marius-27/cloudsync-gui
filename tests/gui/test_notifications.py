"""Desktop notifications report useful outcomes without leaking error text."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from cloudsync_gui.domain.models import (
    CloudAccount,
    NotificationPreferences,
    SyncState,
    SyncStatus,
    TransferSummary,
)
from cloudsync_gui.presentation.notifications import DesktopNotifications

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def test_deduplicates_errors_and_hides_provider_details(
    qapp: QApplication, google_account: CloudAccount
) -> None:
    tray = QSystemTrayIcon()
    notifications = DesktopNotifications(tray, lambda _: google_account)
    failure = SyncStatus(
        account_id=google_account.id,
        state=SyncState.ERROR,
        error_message="token=secret and private filename",
    )
    with (
        patch.object(QSystemTrayIcon, "supportsMessages", return_value=True),
        patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True),
        patch.object(tray, "showMessage") as show,
    ):
        notifications.on_status(failure)
        notifications.on_status(
            replace(failure, state=SyncState.STARTING, error_message=None)
        )
        notifications.on_status(failure)
        assert show.call_count == 1
        assert "secret" not in str(show.call_args)
        assert "private filename" not in str(show.call_args)
        assert show.call_args.args[2] == QSystemTrayIcon.MessageIcon.Critical


def test_warns_and_notifies_only_nonempty_completed_runs(
    qapp: QApplication, google_account: CloudAccount
) -> None:
    tray = QSystemTrayIcon()
    notifications = DesktopNotifications(tray, lambda _: google_account)
    base = SyncStatus(account_id=google_account.id, state=SyncState.SYNCING)
    with (
        patch.object(QSystemTrayIcon, "supportsMessages", return_value=True),
        patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True),
        patch.object(tray, "showMessage") as show,
    ):
        notifications.on_status(base)
        notifications.on_status(replace(base, state=SyncState.IDLE, last_sync_at=NOW))
        assert show.call_count == 0
        changed = replace(
            base,
            state=SyncState.IDLE,
            last_sync_at=NOW + timedelta(seconds=1),
            last_transfers=TransferSummary(uploaded=1),
        )
        notifications.on_status(changed)
        notifications.on_status(changed)
        assert show.call_count == 1
        assert show.call_args.args[2] == QSystemTrayIcon.MessageIcon.Information
        warning = replace(changed, warning_message="Skipped private file")
        notifications.on_status(warning)
        notifications.on_status(warning)
        assert show.call_count == 2
        assert "private file" not in str(show.call_args)
        assert show.call_args.args[2] == QSystemTrayIcon.MessageIcon.Warning


def test_unavailable_tray_does_not_attempt_notification(
    qapp: QApplication, google_account: CloudAccount
) -> None:
    tray = QSystemTrayIcon()
    notifications = DesktopNotifications(tray, lambda _: google_account)
    status = SyncStatus(
        account_id=google_account.id,
        state=SyncState.ERROR,
        error_message="expired",
        sign_in_required=True,
    )
    with (
        patch.object(QSystemTrayIcon, "supportsMessages", return_value=False),
        patch.object(tray, "showMessage") as show,
    ):
        notifications.on_status(status)
    show.assert_not_called()


def test_each_kind_follows_its_preference(
    qapp: QApplication, google_account: CloudAccount
) -> None:
    tray = QSystemTrayIcon()
    chosen = [NotificationPreferences(errors=False, warnings=False, completed=False)]
    notifications = DesktopNotifications(
        tray, lambda _: google_account, preferences=lambda: chosen[0]
    )
    failure = SyncStatus(
        account_id=google_account.id, state=SyncState.ERROR, error_message="boom"
    )
    changed = SyncStatus(
        account_id=google_account.id,
        state=SyncState.IDLE,
        last_sync_at=NOW,
        last_transfers=TransferSummary(uploaded=1),
    )
    warning = replace(
        changed, last_sync_at=NOW + timedelta(seconds=1), warning_message="skipped"
    )
    with (
        patch.object(QSystemTrayIcon, "supportsMessages", return_value=True),
        patch.object(QSystemTrayIcon, "isSystemTrayAvailable", return_value=True),
        patch.object(tray, "showMessage") as show,
    ):
        for status in (failure, changed, warning):
            notifications.on_status(status)
        show.assert_not_called()

        # Turning a kind back on does not replay what was already seen.
        chosen[0] = NotificationPreferences()
        notifications.on_status(warning)
        show.assert_not_called()

        for kind, icon in (
            ("errors", QSystemTrayIcon.MessageIcon.Critical),
            ("warnings", QSystemTrayIcon.MessageIcon.Warning),
            ("completed", QSystemTrayIcon.MessageIcon.Information),
        ):
            show.reset_mock()
            only = {name: name == kind for name in ("errors", "warnings", "completed")}
            chosen[0] = NotificationPreferences(**only)
            fresh = DesktopNotifications(
                tray, lambda _: google_account, preferences=lambda: chosen[0]
            )
            for each in (failure, changed, warning):
                fresh.on_status(each)
            assert [call.args[2] for call in show.call_args_list] == [icon], kind
