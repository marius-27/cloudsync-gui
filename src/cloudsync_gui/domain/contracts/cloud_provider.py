"""The contract every cloud service integration must fulfil."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import PurePosixPath

from cloudsync_gui.domain.models import (
    CloudAccount,
    CompatibilityFailure,
    CompatibilityReport,
    EngineInfo,
    FolderListing,
    FolderListingFailure,
    PreviewFailure,
    ProviderType,
    StorageResult,
    SyncPreview,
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


class ReconcilingProvider(CloudProvider):
    """A provider whose two-way synchronization starts with a full comparison.

    Engines such as ``rclone bisync`` need a first run that compares both
    sides completely and merges them before regular runs can follow. That
    run copies a lot and replaces differing files, so it never starts by
    itself: the application calls :meth:`reconcile` only after the user has
    confirmed it, and the provider reports ``reconciliation_required`` in
    the status until then.
    """

    @abstractmethod
    def reconcile(self, account: CloudAccount) -> None:
        """Run the initial reconciliation once, without blocking.

        Its progress and end are reported through the account's status.
        """


class ForcingProvider(CloudProvider):
    """A provider whose runs stop above the account's deletion limit, and
    can be run once past it (FR-07, D23).

    A run that would delete more than the limit stops without deleting
    anything and reports ``deletion_limit_exceeded`` in the status. The
    application calls :meth:`sync_past_deletion_limit` only after the user
    has confirmed that those deletions are wanted.
    """

    @abstractmethod
    def sync_past_deletion_limit(self, account: CloudAccount) -> None:
        """Synchronize once, carrying out deletions above the limit.

        Does not block; progress and end are reported through the status.
        Later runs have the limit again.
        """


type FolderListCallback = Callable[[FolderListing | FolderListingFailure], None]
type CancelListing = Callable[[], None]


class BrowsingProvider(CloudProvider):
    """A provider that can list an account's cloud folders (D27)."""

    @abstractmethod
    def list_folders(
        self,
        account: CloudAccount,
        folder: PurePosixPath | None,
        on_done: FolderListCallback,
    ) -> CancelListing:
        """List the folders directly inside ``folder``, relative to the
        account's synchronized cloud folder (None: that folder itself).

        Does not block and changes nothing. ``on_done`` is called once,
        possibly before this returns, unless the returned function cancels
        it first.
        """


type PreviewCallback = Callable[[SyncPreview | PreviewFailure], None]
type CancelPreview = Callable[[], None]


class PreviewingProvider(CloudProvider):
    """A provider that can show what its next run would do (FR-07)."""

    @abstractmethod
    def preview(self, account: CloudAccount, on_done: PreviewCallback) -> CancelPreview:
        """Dry-run the account's next run, without blocking.

        For a two-way account whose first run still has to be confirmed,
        that first run is previewed. ``on_done`` is called once, from the
        event loop, unless the returned function cancels it first. The
        account's status is not changed.
        """


type CompatibilityCallback = Callable[
    [CompatibilityReport | CompatibilityFailure], None
]
type CancelCheck = Callable[[], None]


class CompatibilityCheckingProvider(CloudProvider):
    """A provider that can look for items its engine would mishandle (D31).

    The check reads only. It is complete for the problems it looks for,
    within the account's chosen folders, at the time it runs.
    """

    @abstractmethod
    def check_compatibility(
        self, account: CloudAccount, on_done: CompatibilityCallback
    ) -> CancelCheck:
        """Check the account's items, without blocking.

        ``on_done`` is called once, possibly before this returns, unless the
        returned function cancels it first. It may run while the account
        synchronizes; the status is not changed.
        """


type StorageCallback = Callable[[StorageResult], None]


class StorageReportingProvider(CloudProvider):
    """A provider that can say how much space an account has (FR-05)."""

    @abstractmethod
    def fetch_storage(self, account: CloudAccount, on_result: StorageCallback) -> None:
        """Ask the service, without blocking; ``on_result`` is called once.

        Services report what they can: any figure may be missing.
        """
