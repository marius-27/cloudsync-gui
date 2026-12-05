"""Keeping each account's local and cloud space figures up to date (FR-05)."""

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from cloudsync_gui.domain.contracts import CloudProvider, StorageReportingProvider
from cloudsync_gui.domain.models import (
    AccountId,
    AccountStorage,
    CloudAccount,
    LocalUsage,
    ProviderType,
    StorageResult,
    SyncState,
    SyncStatus,
)

CLOUD_INTERVAL = timedelta(minutes=10)
"""Asking the service costs a request (rclone about, the OneDrive API): not
after every run of a busy account."""

type Background = Callable[[Callable[[], object], Callable[[object], None]], None]


class StorageOverview:
    """Measures the local folder and asks the service, then reports both.

    The local folder is walked off the event loop (``background``); the
    cloud is asked through the account's provider when it can say, at most
    every :data:`CLOUD_INTERVAL` unless forced. Every new figure goes to
    ``on_changed`` with everything known so far about the account.
    """

    def __init__(
        self,
        resolve_provider: Callable[[ProviderType], CloudProvider],
        *,
        measure_local: Callable[[Path], LocalUsage],
        background: Background,
        clock: Callable[[], datetime],
        account_of: Callable[[AccountId], CloudAccount | None],
        on_changed: Callable[[AccountId, AccountStorage], None],
        cloud_interval: timedelta = CLOUD_INTERVAL,
    ) -> None:
        self._resolve_provider = resolve_provider
        self._measure_local = measure_local
        self._background = background
        self._clock = clock
        self._account_of = account_of
        self._on_changed = on_changed
        self._cloud_interval = cloud_interval
        self._known: dict[AccountId, AccountStorage] = {}
        self._asked_cloud: dict[AccountId, datetime] = {}
        self._last_sync: dict[AccountId, datetime | None] = {}

    def known(self, account_id: AccountId) -> AccountStorage:
        return self._known.get(account_id, AccountStorage())

    def refresh(self, account: CloudAccount, *, force_cloud: bool = False) -> None:
        """Measure again; ask the cloud too if forced or due."""
        folder = account.sync_target.local_path

        def measure() -> object:
            try:
                return self._measure_local(folder)
            except OSError as error:
                return error

        def measured(result: object) -> None:
            if isinstance(result, LocalUsage):
                self._update(account.id, local=result, local_error=None)
            else:
                self._update(account.id, local=None, local_error=str(result))

        self._background(measure, measured)

        now = self._clock()
        asked = self._asked_cloud.get(account.id)
        if not force_cloud and asked is not None and now - asked < self._cloud_interval:
            return
        provider = self._resolve_provider(account.provider)
        if not isinstance(provider, StorageReportingProvider):
            return
        self._asked_cloud[account.id] = now
        provider.fetch_storage(
            account, lambda result: self._update(account.id, cloud=result)
        )

    def signed_in(self, account: CloudAccount) -> None:
        """The account has just been signed in: ask the service again.

        Measured when the account was added, before its sign-in, the service
        could only say it was not signed in; that answer is dropped at once.
        """
        cloud = self.known(account.id).cloud
        if cloud is not None and cloud.sign_in_required:
            self._update(account.id, cloud=None)
        self.refresh(account, force_cloud=True)

    def on_status(self, status: SyncStatus) -> None:
        """After a run (or a monitor cycle) has ended, measure again."""
        if status.state not in (SyncState.STOPPED, SyncState.IDLE):
            return
        if self._last_sync.get(status.account_id) == status.last_sync_at:
            return
        self._last_sync[status.account_id] = status.last_sync_at
        if status.last_sync_at is None:
            return
        account = self._account_of(status.account_id)
        if account is not None:
            self.refresh(account)

    def _update(self, account_id: AccountId, **changes: object) -> None:
        old = self._known.get(account_id, AccountStorage())
        local = changes.get("local", old.local)
        local_error = changes.get("local_error", old.local_error)
        cloud = changes.get("cloud", old.cloud)
        assert local is None or isinstance(local, LocalUsage)
        assert local_error is None or isinstance(local_error, str)
        assert cloud is None or isinstance(cloud, StorageResult)
        new = AccountStorage(local=local, local_error=local_error, cloud=cloud)
        self._known[account_id] = new
        if new != old:
            self._on_changed(account_id, new)
