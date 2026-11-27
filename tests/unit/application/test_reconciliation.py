"""The initial reconciliation use case and the status flag that asks for it."""

import pytest

from cloudsync_gui.application.errors import (
    EngineNotInstalledError,
    ReconciliationNotConfirmedError,
    ReconciliationNotSupportedError,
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
from tests.fakes import FakeProvider, FakeReconcilingProvider


@pytest.fixture
def google_drive() -> FakeReconcilingProvider:
    return FakeReconcilingProvider(ProviderType.GOOGLE_DRIVE)


@pytest.fixture
def onedrive() -> FakeProvider:
    return FakeProvider(ProviderType.ONEDRIVE)


@pytest.fixture
def service(
    google_drive: FakeReconcilingProvider, onedrive: FakeProvider
) -> SyncService:
    providers = {
        ProviderType.GOOGLE_DRIVE: google_drive,
        ProviderType.ONEDRIVE: onedrive,
    }
    return SyncService(providers.__getitem__)


class TestReconcileUseCase:
    def test_runs_once_confirmed(
        self,
        service: SyncService,
        google_drive: FakeReconcilingProvider,
        google_account: CloudAccount,
    ) -> None:
        service.reconcile(google_account, confirmed=True)
        assert google_drive.calls == [("reconcile", google_account.id)]

    def test_never_runs_without_confirmation(
        self,
        service: SyncService,
        google_drive: FakeReconcilingProvider,
        google_account: CloudAccount,
    ) -> None:
        with pytest.raises(ReconciliationNotConfirmedError):
            service.reconcile(google_account)
        assert google_drive.calls == []

    def test_engines_without_reconciliation_are_refused(
        self, service: SyncService, onedrive_account: CloudAccount
    ) -> None:
        with pytest.raises(ReconciliationNotSupportedError):
            service.reconcile(onedrive_account, confirmed=True)

    def test_engine_must_be_installed(
        self,
        service: SyncService,
        google_drive: FakeReconcilingProvider,
        google_account: CloudAccount,
    ) -> None:
        google_drive.engine_installed = False
        with pytest.raises(EngineNotInstalledError):
            service.reconcile(google_account, confirmed=True)
        assert google_drive.calls == []

    def test_not_while_synchronizing(
        self,
        service: SyncService,
        google_drive: FakeReconcilingProvider,
        google_account: CloudAccount,
    ) -> None:
        service.reconcile(google_account, confirmed=True)
        with pytest.raises(SyncAlreadyRunningError):
            service.reconcile(google_account, confirmed=True)
        assert len(google_drive.calls) == 1


class TestStatusFlag:
    def starting(self) -> SyncStatus:
        return SyncStatus(account_id=AccountId("a")).transition_to(SyncState.STARTING)

    def test_failure_can_require_reconciliation(self) -> None:
        status = self.starting().fail("compare first", reconciliation_required=True)
        assert status.reconciliation_required
        assert not status.sign_in_required

    def test_cleared_when_moving_on(self) -> None:
        failed = self.starting().fail("compare first", reconciliation_required=True)
        assert not failed.transition_to(SyncState.STARTING).reconciliation_required

    def test_only_errors_can_require_it(self) -> None:
        with pytest.raises(DomainValidationError, match="reconciliation"):
            SyncStatus(account_id=AccountId("a"), reconciliation_required=True)
