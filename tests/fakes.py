"""Test doubles that stand in for real sync engines."""

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
)


class FakeProvider(CloudProvider):
    """An in-memory provider that records calls instead of running processes."""

    def __init__(
        self,
        provider_type: ProviderType = ProviderType.ONEDRIVE,
        *,
        engine_installed: bool = True,
    ) -> None:
        self._provider_type = provider_type
        self.engine_installed = engine_installed
        self.calls: list[tuple[str, AccountId]] = []
        self._statuses: dict[AccountId, SyncStatus] = {}

    @property
    def provider_type(self) -> ProviderType:
        return self._provider_type

    def check_engine(self) -> EngineInfo:
        return EngineInfo(
            name=f"fake-{self._provider_type}",
            installed=self.engine_installed,
            version="1.0" if self.engine_installed else None,
        )

    def start_sync(self, account: CloudAccount) -> None:
        self.calls.append(("start", account.id))
        self._statuses[account.id] = self.get_status(account).transition_to(
            SyncState.STARTING
        )

    def stop_sync(self, account: CloudAccount) -> None:
        self.calls.append(("stop", account.id))
        self._statuses[account.id] = SyncStatus(account_id=account.id)

    def get_status(self, account: CloudAccount) -> SyncStatus:
        return self._statuses.get(account.id, SyncStatus(account_id=account.id))
