"""User-facing names for domain values."""

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import ProviderType, SyncState

_CONTEXT = "labels"


def provider_label(provider: ProviderType) -> str:
    """The service's name as shown to the user."""
    names = {
        ProviderType.ONEDRIVE: "OneDrive",
        ProviderType.GOOGLE_DRIVE: "Google Drive",
    }
    return names[provider]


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
