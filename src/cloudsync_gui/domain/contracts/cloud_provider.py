"""The contract every cloud service integration must fulfil."""

from abc import ABC, abstractmethod

from cloudsync_gui.domain.models import (
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncStatus,
)


class CloudProvider(ABC):
    """Common interface for OneDrive, Google Drive and future services.

    The application layer talks only to this interface, never to a concrete
    engine. Each service gets an adapter in the infrastructure layer that
    translates these calls into commands for its engine (Adapter Pattern).

    The methods must not block: synchronization runs in external processes,
    and the GUI has to stay responsive while they run.
    """

    @property
    @abstractmethod
    def provider_type(self) -> ProviderType:
        """The cloud service this provider handles."""

    @abstractmethod
    def check_engine(self) -> EngineInfo:
        """Report whether the sync engine is installed, and its version."""

    @abstractmethod
    def start_sync(self, account: CloudAccount) -> None:
        """Start synchronizing the account's sync target.

        Returns as soon as the synchronization has been started.
        """

    @abstractmethod
    def sync_now(self, account: CloudAccount) -> None:
        """Synchronize the account once, then stop (a manual synchronization).

        Returns as soon as the run has been started; its progress and end
        are reported through the account's status.
        """

    @abstractmethod
    def stop_sync(self, account: CloudAccount) -> None:
        """Stop the account's synchronization, if one is running."""

    @abstractmethod
    def get_status(self, account: CloudAccount) -> SyncStatus:
        """Return the current synchronization status of the account."""
