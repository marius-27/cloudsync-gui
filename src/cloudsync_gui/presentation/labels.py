"""User-facing names for domain values."""

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import ProviderType, SyncState, SyncStatus

_CONTEXT = "labels"


def provider_label(provider: ProviderType) -> str:
    """The service's name as shown to the user."""
    names = {
        ProviderType.ONEDRIVE: "OneDrive",
        ProviderType.GOOGLE_DRIVE: "Google Drive",
    }
    return names[provider]


def provider_description(provider: ProviderType) -> str:
    """One line explaining what connecting this service involves."""
    texts = {
        ProviderType.ONEDRIVE: QCoreApplication.translate(
            _CONTEXT,
            "Personal and work Microsoft accounts. Uses the onedrive client.",
        ),
        ProviderType.GOOGLE_DRIVE: QCoreApplication.translate(
            _CONTEXT, "Google accounts. Uses rclone."
        ),
    }
    return texts[provider]


def state_label(state: SyncState) -> str:
    """A short, translatable description of a synchronization state."""
    texts = {
        SyncState.STOPPED: QCoreApplication.translate(_CONTEXT, "Stopped"),
        SyncState.STARTING: QCoreApplication.translate(_CONTEXT, "Starting…"),
        SyncState.IDLE: QCoreApplication.translate(_CONTEXT, "Up to date"),
        SyncState.SYNCING: QCoreApplication.translate(_CONTEXT, "Syncing…"),
        SyncState.STOPPING: QCoreApplication.translate(_CONTEXT, "Stopping…"),
        SyncState.ERROR: QCoreApplication.translate(_CONTEXT, "Error"),
    }
    return texts[state]


def status_message(account_name: str, status: SyncStatus) -> str:
    """One sentence about an account's synchronization, for the status bar.

    Times are shown in the computer's local time zone.
    """

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    last = (
        status.last_sync_at.astimezone().strftime("%H:%M")
        if status.last_sync_at is not None
        else None
    )
    if status.state is SyncState.ERROR:
        return tr("'{name}': {error}").format(
            name=account_name, error=status.error_message
        )
    if status.state is SyncState.STOPPED and last is not None:
        return tr("'{name}' was synchronized at {time}.").format(
            name=account_name, time=last
        )
    if status.state is SyncState.IDLE and last is not None:
        return tr("'{name}' is up to date (synchronized at {time}).").format(
            name=account_name, time=last
        )
    return tr("'{name}': {state}").format(
        name=account_name, state=state_label(status.state)
    )
