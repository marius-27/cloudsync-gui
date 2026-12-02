"""Coordinates synchronizations without knowing which engine runs them."""

from collections.abc import Callable, Collection, Iterable
from pathlib import Path

from cloudsync_gui.application.errors import (
    ApplicationError,
    CompatibilityCheckNotSupportedError,
    DeletionsNotConfirmedError,
    EmptyFolderError,
    EngineNotInstalledError,
    ForcedRunNotSupportedError,
    LocalFolderError,
    OverlappingSyncError,
    PreviewNotSupportedError,
    ReconciliationNotConfirmedError,
    ReconciliationNotSupportedError,
    SyncAlreadyRunningError,
    UnsupportedEngineVersionError,
)
from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import (
    CancelCheck,
    CancelPreview,
    CloudProvider,
    CompatibilityCallback,
    CompatibilityCheckingProvider,
    ForcingProvider,
    PreviewCallback,
    PreviewingProvider,
    ReconcilingProvider,
)
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncStatus,
    paths_overlap,
)

type ProviderResolver = Callable[[ProviderType], CloudProvider]
"""Returns the provider that handles a given cloud service."""
type AccountList = Callable[[], Iterable[CloudAccount]]
"""Every saved account, to find those sharing a folder."""
type FolderOverlap = Callable[[Path, Path], bool]
"""Whether two local folders share files (one is, or lies in, the other)."""
type FolderCheck = Callable[[CloudAccount], str | None]
"""Why the account's local folder cannot be synchronized now, or None."""


class SyncService:
    """Starts, stops and reports synchronizations for any cloud account.

    The service receives a ``ProviderResolver`` instead of creating providers
    itself (Dependency Injection), so tests can pass fake providers and new
    cloud services need no change here.
    """

    def __init__(
        self,
        resolve_provider: ProviderResolver,
        *,
        accounts: AccountList = tuple,
        folders_overlap: FolderOverlap = paths_overlap,
        folder_problem: FolderCheck = lambda _: None,
        emptied_folder: FolderCheck = lambda _: None,
        back_up: BackUp = no_backup,
    ) -> None:
        """``accounts`` lets the service refuse a run whose folder overlaps
        one synchronizing now; ``folders_overlap`` decides what overlaps
        (the application resolves symbolic links first). ``folder_problem``
        checks the local folder itself before every run (FR-07), and
        ``emptied_folder`` whether it was emptied since the last run.
        ``back_up`` saves the settings before a reconciliation (D22)."""
        self._resolve_provider = resolve_provider
        self._accounts = accounts
        self._folders_overlap = folders_overlap
        self._folder_problem = folder_problem
        self._emptied_folder = emptied_folder
        self._back_up = back_up

    def start(self, account: CloudAccount) -> None:
        """Start synchronizing ``account`` continuously.

        Raises:
            EngineNotInstalledError: The account's engine is missing.
            UnsupportedEngineVersionError: The engine's version is too old
                or could not be determined.
            SyncAlreadyRunningError: The account is already synchronizing.
            OverlappingSyncError: Another account sharing its files is
                synchronizing.
            LocalFolderError: The local folder is missing, unusable or a
                place that must never be synchronized.
        """
        self._ready_provider(account).start_sync(account)

    def start_automatically(
        self,
        profiles: Iterable[AccountProfile],
        *,
        providers: Collection[ProviderType] | None = None,
    ) -> dict[AccountId, ApplicationError]:
        """Start every profile marked to start with the application.

        One account that cannot start does not keep the others from doing so:
        each failure is returned, keyed by account, instead of raised.
        ``providers`` limits this to services with a continuous mode.
        """
        failures: dict[AccountId, ApplicationError] = {}
        for profile in profiles:
            if not profile.start_automatically:
                continue
            if providers is not None and profile.provider not in providers:
                continue
            try:
                self.start(profile.account)
            except ApplicationError as error:
                failures[profile.id] = error
        return failures

    def sync_now(self, account: CloudAccount) -> None:
        """Synchronize ``account`` once (a manual synchronization).

        Raises:
            EngineNotInstalledError: The account's engine is missing.
            UnsupportedEngineVersionError: The engine's version is too old
                or could not be determined.
            SyncAlreadyRunningError: The account is already synchronizing,
                continuously or once; one engine run per account at a time.
            OverlappingSyncError: Another account sharing its files is
                synchronizing.
            LocalFolderError: The local folder is missing, unusable or a
                place that must never be synchronized.
        """
        self._ready_provider(account).sync_now(account)

    def reconcile(self, account: CloudAccount, *, confirmed: bool = False) -> None:
        """Run the account's initial reconciliation, once the user agreed.

        The first two-way run compares both sides completely and copies or
        replaces many files, so it is never started without ``confirmed``.

        Raises:
            ReconciliationNotConfirmedError: ``confirmed`` is not set.
            ReconciliationNotSupportedError: The account's engine has no
                initial reconciliation.
            EngineNotInstalledError: The account's engine is missing.
            UnsupportedEngineVersionError: The engine is too old or unknown.
            SyncAlreadyRunningError: The account is already synchronizing.
            OverlappingSyncError: Another account sharing its files is
                synchronizing.
            LocalFolderError: The local folder is missing, unusable or a
                place that must never be synchronized.
            ConfigurationBackupError: The settings could not be backed up
                first; the reconciliation did not start.
        """
        if not confirmed:
            raise ReconciliationNotConfirmedError(
                f"The first two-way synchronization of '{account.display_name}' "
                "must be confirmed before it runs."
            )
        provider = self._ready_provider(account)
        if not isinstance(provider, ReconcilingProvider):
            raise ReconciliationNotSupportedError(
                f"'{account.display_name}' needs no initial reconciliation."
            )
        self._back_up(f"before reconciling '{account.display_name}'")
        provider.reconcile(account)

    def sync_past_deletion_limit(
        self, account: CloudAccount, *, confirmed: bool = False
    ) -> None:
        """Synchronize once, carrying out the deletions that stopped the last
        run at the account's deletion limit (D23).

        Never without ``confirmed``: the user must have seen how many files
        would be deleted, and where. The settings are backed up first. Only
        this run goes past the limit; the next ones stop at it again.

        Raises:
            DeletionsNotConfirmedError: ``confirmed`` is not set.
            ForcedRunNotSupportedError: The account's engine cannot do it.
            ConfigurationBackupError: The settings could not be backed up;
                nothing was started.
            ApplicationError: As for :meth:`sync_now` (engine, folder, a run
                going on, an overlapping account).
        """
        if not confirmed:
            raise DeletionsNotConfirmedError(
                f"Deleting more files than the limit of '{account.display_name}' "
                "allows must be confirmed first."
            )
        provider = self._ready_provider(account)
        if not isinstance(provider, ForcingProvider):
            raise ForcedRunNotSupportedError(
                f"'{account.display_name}' cannot synchronize past its deletion limit."
            )
        self._back_up(f"before deleting past the limit of '{account.display_name}'")
        provider.sync_past_deletion_limit(account)

    def preview(self, account: CloudAccount, on_done: PreviewCallback) -> CancelPreview:
        """Show what the account's next run would do, without doing it.

        A dry run of the engine (FR-07), for the first two-way run if it is
        still to be confirmed. ``on_done`` receives the preview, or why
        there is none. The same checks as for a real run come first.

        Raises:
            PreviewNotSupportedError: The engine has no dry run.
            ApplicationError: As for :meth:`sync_now` (engine, folder, a run
                going on, an overlapping account).
        """
        provider = self._ready_provider(account)
        if not isinstance(provider, PreviewingProvider):
            raise PreviewNotSupportedError(
                f"What a run of '{account.display_name}' would do cannot be shown."
            )
        return provider.preview(account, on_done)

    def check_compatibility(
        self, account: CloudAccount, on_done: CompatibilityCallback
    ) -> CancelCheck:
        """Look for items the account's engine would skip or confuse (D31).

        Read-only, so it may run while the account synchronizes and needs
        none of a run's checks. ``on_done`` receives the report, or why
        there is none.

        Raises:
            CompatibilityCheckNotSupportedError: The engine has no such check.
        """
        provider = self._resolve_provider(account.provider)
        if not isinstance(provider, CompatibilityCheckingProvider):
            raise CompatibilityCheckNotSupportedError(
                f"The items of '{account.display_name}' cannot be checked."
            )
        return provider.check_compatibility(account, on_done)

    def _ready_provider(self, account: CloudAccount) -> CloudProvider:
        """The account's provider, after checking it can run right now."""
        provider = self._resolve_provider(account.provider)

        engine = provider.check_engine()
        if not engine.installed:
            raise EngineNotInstalledError(
                f"{engine.name} is not installed; it is required for "
                f"'{account.display_name}'"
            )
        if not engine.supported:
            if engine.unsupported_reason:
                raise UnsupportedEngineVersionError(engine.unsupported_reason)
            installed = engine.version or "an unknown version"
            required = engine.minimum_version or "a newer version"
            raise UnsupportedEngineVersionError(
                f"{engine.name} {installed} is not supported; "
                f"{required} or newer is required"
            )

        if provider.get_status(account).is_active:
            raise SyncAlreadyRunningError(
                f"'{account.display_name}' is already synchronizing"
            )
        problem = self._folder_problem(account)
        if problem is not None:
            raise LocalFolderError(problem)
        emptied = self._emptied_folder(account)
        if emptied is not None:
            raise EmptyFolderError(emptied)
        self._check_no_overlapping_run(account)
        return provider

    def _check_no_overlapping_run(self, account: CloudAccount) -> None:
        """Refuse to run while an account sharing its files is running.

        Whatever the engines: OneDrive's client and rclone on the same
        files are as dangerous as two rclone runs. The account itself is
        among the saved ones, but was just found not running.
        """
        folder = account.sync_target.local_path
        for other in self._accounts():
            other_folder = other.sync_target.local_path
            if not self._folders_overlap(folder, other_folder):
                continue
            if self.status(other).is_active:
                raise OverlappingSyncError(
                    f"'{account.display_name}' cannot synchronize now: its "
                    f"folder {folder} shares files with {other_folder}, which "
                    f"'{other.display_name}' is synchronizing. Two "
                    "synchronizations of the same files can overwrite each "
                    "other's changes."
                )

    def active(self, profiles: Iterable[AccountProfile]) -> list[AccountProfile]:
        """The profiles whose engine is running or about to run."""
        return [p for p in profiles if self.status(p.account).is_active]

    def stop_all(self, profiles: Iterable[AccountProfile]) -> list[AccountProfile]:
        """Ask every running synchronization to stop; returns those asked.

        Stopping takes a moment (each engine finishes cleanly first): follow
        the statuses to know when they have all ended. Engines waiting to be
        started again are stopped too; they end at once, so they are not
        among those returned.
        """
        profiles = list(profiles)
        running = self.active(profiles)
        for profile in profiles:
            self.stop(profile.account)
        return running

    def stop(self, account: CloudAccount) -> None:
        """Stop synchronizing ``account``, or cancel its restart (D36).

        Does nothing if it is neither active nor waiting to be started again.
        """
        provider = self._resolve_provider(account.provider)
        status = provider.get_status(account)
        if status.is_active or status.restart_pending:
            provider.stop_sync(account)

    def status(self, account: CloudAccount) -> SyncStatus:
        """Return the current synchronization status of ``account``."""
        return self._resolve_provider(account.provider).get_status(account)
