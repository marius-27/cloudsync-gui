"""Risky changes back up the settings first, and stop if they cannot (D22)."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from cloudsync_gui.application.accounts import (
    AccountDataCleanup,
    AccountDisconnection,
    DeletionLimitChange,
    DirectionChange,
    IntervalChange,
)
from cloudsync_gui.application.errors import (
    ConfigurationBackupError,
    ReconciliationNotConfirmedError,
)
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
)
from tests.fakes import FakeReconcilingProvider

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


class LoggingRepository(AccountRepository):
    def __init__(self, log: list[str], profile: AccountProfile) -> None:
        self.log = log
        self.profiles = {profile.id: profile}

    def list_all(self) -> list[AccountProfile]:
        return list(self.profiles.values())

    def get(self, account_id: AccountId) -> AccountProfile | None:
        return self.profiles.get(account_id)

    def save(self, profile: AccountProfile) -> None:
        self.log.append("save")
        self.profiles[profile.id] = profile

    def remove(self, account_id: AccountId) -> None:
        self.log.append("remove")
        self.profiles.pop(account_id, None)


class LoggingCleanup(AccountDataCleanup):
    def __init__(self, log: list[str]) -> None:
        self.log = log

    def remove_account_data(self, account: CloudAccount) -> None:
        self.log.append("cleanup")


def backup_into(log: list[str]) -> Callable[[str], None]:
    def back_up(reason: str) -> None:
        log.append(f"backup: {reason}")

    return back_up


def failing_backup(_reason: str) -> None:
    raise ConfigurationBackupError("disk full")


def stopped(account: CloudAccount) -> SyncStatus:
    return SyncStatus(account_id=account.id, state=SyncState.STOPPED)


@pytest.fixture
def profile(google_account: CloudAccount) -> AccountProfile:
    return AccountProfile(account=google_account, created_at=NOW)


type Change = Callable[[AccountRepository, Callable[[str], object]], object]

CHANGES: dict[str, tuple[Change, str]] = {
    "direction": (
        lambda repository, back_up: DirectionChange(
            repository=repository, status_of=stopped, back_up=back_up
        ).change(repository.list_all()[0], SyncDirection.UPLOAD_ONLY, confirmed=True),
        "before changing the direction of 'Work'",
    ),
    "interval": (
        lambda repository, back_up: IntervalChange(
            repository=repository, back_up=back_up
        ).change(repository.list_all()[0], 3600),
        "before changing the interval of 'Work'",
    ),
    "deletion limit": (
        lambda repository, back_up: DeletionLimitChange(
            repository=repository, back_up=back_up
        ).change(repository.list_all()[0], 20),
        "before changing the deletion limit of 'Work'",
    ),
}


@pytest.mark.parametrize("name", CHANGES)
def test_a_change_is_saved_after_the_backup(profile: AccountProfile, name: str) -> None:
    change, reason = CHANGES[name]
    log: list[str] = []
    change(LoggingRepository(log, profile), backup_into(log))
    assert log == [f"backup: {reason}", "save"]


@pytest.mark.parametrize("name", CHANGES)
def test_without_a_backup_nothing_is_saved(profile: AccountProfile, name: str) -> None:
    change, _ = CHANGES[name]
    log: list[str] = []
    repository = LoggingRepository(log, profile)
    with pytest.raises(ConfigurationBackupError):
        change(repository, failing_backup)
    assert log == []
    assert repository.list_all() == [profile]


def disconnection(
    log: list[str], profile: AccountProfile, back_up: Callable[[str], object]
) -> tuple[AccountDisconnection, LoggingRepository]:
    repository = LoggingRepository(log, profile)
    use_case = AccountDisconnection(
        repository=repository,
        status_of=stopped,
        cleanups={provider: LoggingCleanup(log) for provider in ProviderType},
        back_up=back_up,
    )
    return use_case, repository


def test_an_account_is_backed_up_before_any_of_its_data_is_removed(
    profile: AccountProfile,
) -> None:
    log: list[str] = []
    use_case, _ = disconnection(log, profile, backup_into(log))
    use_case.disconnect(profile)
    assert log == ["backup: before removing account 'Work'", "cleanup", "remove"]


def test_without_a_backup_the_account_is_not_removed(
    profile: AccountProfile,
) -> None:
    log: list[str] = []
    use_case, repository = disconnection(log, profile, failing_backup)
    with pytest.raises(ConfigurationBackupError):
        use_case.disconnect(profile)
    assert log == []
    assert repository.list_all() == [profile]


def reconciling_service(
    provider: FakeReconcilingProvider, back_up: Callable[[str], object]
) -> SyncService:
    return SyncService(lambda _: provider, back_up=back_up)


def test_a_reconciliation_starts_after_the_backup(
    google_account: CloudAccount,
) -> None:
    provider = FakeReconcilingProvider(ProviderType.GOOGLE_DRIVE)
    log: list[str] = []
    reconciling_service(provider, backup_into(log)).reconcile(
        google_account, confirmed=True
    )
    assert log == ["backup: before reconciling 'Work'"]
    assert provider.calls == [("reconcile", google_account.id)]


def test_without_a_backup_the_reconciliation_does_not_start(
    google_account: CloudAccount,
) -> None:
    provider = FakeReconcilingProvider(ProviderType.GOOGLE_DRIVE)
    with pytest.raises(ConfigurationBackupError):
        reconciling_service(provider, failing_backup).reconcile(
            google_account, confirmed=True
        )
    assert provider.calls == []


def test_an_unconfirmed_reconciliation_takes_no_backup(
    google_account: CloudAccount,
) -> None:
    provider = FakeReconcilingProvider(ProviderType.GOOGLE_DRIVE)
    log: list[str] = []
    with pytest.raises(ReconciliationNotConfirmedError):
        reconciling_service(provider, backup_into(log)).reconcile(google_account)
    assert log == []
