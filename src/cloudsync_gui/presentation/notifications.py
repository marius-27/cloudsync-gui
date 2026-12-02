"""Desktop notifications for meaningful synchronization outcomes."""

from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QSystemTrayIcon

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    NotificationPreferences,
    SyncState,
    SyncStatus,
)


class DesktopNotifications(QObject):
    """Notify once per problem; avoid routine empty-sync notifications.

    A run that failed because the service could not be reached, or refused
    requests for a while, is not notified: it is tried again by itself, and
    the card and the tray show it.

    Preferences only decide what is shown: problems are still tracked while
    their kind is turned off, so turning it back on does not replay them.
    """

    def __init__(
        self,
        tray: QSystemTrayIcon,
        account_of: Callable[[AccountId], CloudAccount | None],
        parent: QObject | None = None,
        preferences: Callable[[], NotificationPreferences] = NotificationPreferences,
    ) -> None:
        super().__init__(parent)
        self._tray = tray
        self._account_of = account_of
        self._preferences = preferences
        self._previous: dict[AccountId, SyncStatus] = {}
        self._errors: dict[AccountId, tuple[object, ...]] = {}
        self._warnings: dict[AccountId, str] = {}

    def on_status(self, status: SyncStatus) -> None:
        account = self._account_of(status.account_id)
        if account is None:
            self._previous.pop(status.account_id, None)
            self._errors.pop(status.account_id, None)
            self._warnings.pop(status.account_id, None)
            return
        previous = self._previous.get(status.account_id)
        self._previous[status.account_id] = status
        completed = (
            status.state in (SyncState.IDLE, SyncState.STOPPED)
            and status.last_sync_at is not None
            and (previous is None or previous.last_sync_at != status.last_sync_at)
        )
        if completed:
            self._errors.pop(status.account_id, None)
            if not status.warning_message:
                self._warnings.pop(status.account_id, None)

        if status.state is SyncState.ERROR:
            error = (
                status.error_message,
                status.sign_in_required,
                status.reconciliation_required,
                status.deletion_limit_exceeded,
            )
            if self._errors.get(status.account_id) != error:
                self._errors[status.account_id] = error
                if status.offline or status.rate_limited:
                    # Retried by itself; the card and the tray show it.
                    return
                if status.sign_in_required:
                    message = self.tr("Sign in again to continue synchronization.")
                elif status.reconciliation_required:
                    message = self.tr("Review the first synchronization to continue.")
                elif status.deletion_limit_exceeded:
                    message = self.tr("Review the deletion limit to continue.")
                else:
                    message = self.tr(
                        "Synchronization failed. Open CloudSync GUI for details."
                    )
                if self._preferences().errors:
                    self._show(
                        account.display_name,
                        message,
                        QSystemTrayIcon.MessageIcon.Critical,
                    )
            return

        if (
            status.warning_message
            and self._warnings.get(status.account_id) != status.warning_message
        ):
            self._warnings[status.account_id] = status.warning_message
            if self._preferences().warnings:
                self._show(
                    account.display_name,
                    self.tr(
                        "Synchronization has a warning. Open CloudSync GUI for details."
                    ),
                    QSystemTrayIcon.MessageIcon.Warning,
                )
        elif (
            completed
            and not status.warning_message
            and status.last_transfers is not None
            and not status.last_transfers.is_empty
            and self._preferences().completed
        ):
            self._show(
                account.display_name,
                self.tr("Synchronization completed with changes."),
                QSystemTrayIcon.MessageIcon.Information,
            )
        if status.state is SyncState.STOPPED and not completed:
            self._errors.pop(status.account_id, None)

    def _show(
        self, title: str, message: str, icon: QSystemTrayIcon.MessageIcon
    ) -> None:
        if (
            QSystemTrayIcon.supportsMessages()
            and QSystemTrayIcon.isSystemTrayAvailable()
        ):
            self._tray.showMessage(title, message, icon)
