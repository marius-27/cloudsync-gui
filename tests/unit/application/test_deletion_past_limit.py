"""The confirmed run past the deletion limit (D23), and its status flag."""

import pytest

from cloudsync_gui.application.errors import (
    ConfigurationBackupError,
    DeletionsNotConfirmedError,
    EmptyFolderError,
    ForcedRunNotSupportedError,
    SyncAlreadyRunningError,
)
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SyncState,
    SyncStatus,
)
from tests.fakes import FakeForcingProvider, FakeProvider


def make(
    provider: FakeProvider,
    log: list[str] | None = None,
    *,
    backup_fails: bool = False,
    emptied: str | None = None,
) -> SyncService:
    def back_up(reason: str) -> None:
        if backup_fails:
            raise ConfigurationBackupError("disk full")
        if log is not None:
            log.append(reason)

    return SyncService(
        lambda _: provider, back_up=back_up, emptied_folder=lambda _: emptied
    )


@pytest.fixture
def provider() -> FakeForcingProvider:
    return FakeForcingProvider(ProviderType.GOOGLE_DRIVE)


def test_runs_once_confirmed_after_a_backup(
    provider: FakeForcingProvider, google_account: CloudAccount
) -> None:
    log: list[str] = []
    make(provider, log).sync_past_deletion_limit(google_account, confirmed=True)
    assert log == ["before deleting past the limit of 'Work'"]
    assert provider.calls == [("sync_past_deletion_limit", google_account.id)]


def test_never_runs_without_confirmation(
    provider: FakeForcingProvider, google_account: CloudAccount
) -> None:
    log: list[str] = []
    with pytest.raises(DeletionsNotConfirmedError):
        make(provider, log).sync_past_deletion_limit(google_account)
    assert provider.calls == []
    assert log == []


def test_never_runs_without_a_backup(
    provider: FakeForcingProvider, google_account: CloudAccount
) -> None:
    with pytest.raises(ConfigurationBackupError):
        make(provider, backup_fails=True).sync_past_deletion_limit(
            google_account, confirmed=True
        )
    assert provider.calls == []


def test_the_usual_checks_come_first(
    provider: FakeForcingProvider, google_account: CloudAccount
) -> None:
    service = make(provider, emptied="The folder was emptied")
    with pytest.raises(EmptyFolderError):
        service.sync_past_deletion_limit(google_account, confirmed=True)
    provider.start_sync(google_account)
    with pytest.raises(SyncAlreadyRunningError):
        make(provider).sync_past_deletion_limit(google_account, confirmed=True)
    assert provider.calls == [("start", google_account.id)]


def test_engines_without_it_are_refused(google_account: CloudAccount) -> None:
    with pytest.raises(ForcedRunNotSupportedError):
        make(FakeProvider(ProviderType.GOOGLE_DRIVE)).sync_past_deletion_limit(
            google_account, confirmed=True
        )


class TestStatusFlag:
    def test_only_an_error_can_have_it(self) -> None:
        with pytest.raises(DomainValidationError):
            SyncStatus(account_id=AccountId("a"), deletion_limit_exceeded=True)

    def test_set_by_a_failure_and_cleared_by_the_next_start(self) -> None:
        running = SyncStatus(account_id=AccountId("a"), state=SyncState.SYNCING)
        failed = running.fail("too many", deletion_limit_exceeded=True)
        assert failed.deletion_limit_exceeded
        assert not running.fail("other").deletion_limit_exceeded
        assert not failed.transition_to(SyncState.STARTING).deletion_limit_exceeded
