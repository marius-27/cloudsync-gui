"""SyncService use cases, run against fake providers."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from cloudsync_gui.application.errors import (
    ApplicationError,
    EngineNotInstalledError,
    SyncAlreadyRunningError,
    UnsupportedEngineVersionError,
)
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
)
from tests.fakes import FakeProvider


@pytest.fixture
def onedrive() -> FakeProvider:
    return FakeProvider(ProviderType.ONEDRIVE)


@pytest.fixture
def google_drive() -> FakeProvider:
    return FakeProvider(ProviderType.GOOGLE_DRIVE, engine_installed=False)


@pytest.fixture
def service(onedrive: FakeProvider, google_drive: FakeProvider) -> SyncService:
    providers = {
        ProviderType.ONEDRIVE: onedrive,
        ProviderType.GOOGLE_DRIVE: google_drive,
    }
    return SyncService(providers.__getitem__)


def test_start_delegates_to_the_account_provider(
    service: SyncService, onedrive: FakeProvider, onedrive_account: CloudAccount
) -> None:
    service.start(onedrive_account)

    assert onedrive.calls == [("start", onedrive_account.id)]
    assert service.status(onedrive_account).state is SyncState.STARTING


def test_start_twice_is_rejected(
    service: SyncService, onedrive: FakeProvider, onedrive_account: CloudAccount
) -> None:
    service.start(onedrive_account)

    with pytest.raises(SyncAlreadyRunningError):
        service.start(onedrive_account)
    assert onedrive.calls == [("start", onedrive_account.id)]


def test_start_without_engine_is_rejected(
    service: SyncService, google_drive: FakeProvider, google_account: CloudAccount
) -> None:
    with pytest.raises(EngineNotInstalledError, match="not installed"):
        service.start(google_account)
    assert google_drive.calls == []


def test_start_with_unsupported_engine_is_rejected(
    onedrive_account: CloudAccount,
) -> None:
    class OldEngine(FakeProvider):
        def check_engine(self) -> EngineInfo:
            return EngineInfo(
                name="onedrive",
                installed=True,
                version="v2.4.25",
                supported=False,
                minimum_version="v2.5.0",
            )

    provider = OldEngine()
    with pytest.raises(UnsupportedEngineVersionError, match=r"v2\.5\.0 or newer"):
        SyncService(lambda _type: provider).start(onedrive_account)
    assert provider.calls == []


def test_unsupported_engine_reason_is_shown_as_is(
    onedrive_account: CloudAccount,
) -> None:
    class NoDrive(FakeProvider):
        def check_engine(self) -> EngineInfo:
            return EngineInfo(
                name="rclone",
                installed=True,
                version="v1.76.0",
                supported=False,
                unsupported_reason="This rclone build has no Google Drive backend.",
            )

    with pytest.raises(UnsupportedEngineVersionError) as raised:
        SyncService(lambda _type: NoDrive()).start(onedrive_account)
    assert str(raised.value) == "This rclone build has no Google Drive backend."


def test_stop_is_idempotent(
    service: SyncService, onedrive: FakeProvider, onedrive_account: CloudAccount
) -> None:
    service.start(onedrive_account)
    service.stop(onedrive_account)
    service.stop(onedrive_account)

    assert onedrive.calls == [
        ("start", onedrive_account.id),
        ("stop", onedrive_account.id),
    ]
    assert not service.status(onedrive_account).is_active


def test_stop_inactive_account_does_nothing(
    service: SyncService, onedrive: FakeProvider, onedrive_account: CloudAccount
) -> None:
    service.stop(onedrive_account)
    assert onedrive.calls == []


def test_application_errors_share_a_base_class() -> None:
    assert issubclass(EngineNotInstalledError, ApplicationError)
    assert issubclass(SyncAlreadyRunningError, ApplicationError)
    assert issubclass(UnsupportedEngineVersionError, ApplicationError)


# --- manual synchronization ---------------------------------------------------


def test_sync_now_delegates_to_the_account_provider(
    service: SyncService, onedrive: FakeProvider, onedrive_account: CloudAccount
) -> None:
    service.sync_now(onedrive_account)
    assert onedrive.calls == [("sync_now", onedrive_account.id)]


def test_sync_now_checks_the_engine_first(
    service: SyncService, google_drive: FakeProvider, google_account: CloudAccount
) -> None:
    with pytest.raises(EngineNotInstalledError):
        service.sync_now(google_account)
    assert google_drive.calls == []


@pytest.mark.parametrize("first", ["start", "sync_now"])
def test_one_engine_run_per_account(
    service: SyncService,
    onedrive: FakeProvider,
    onedrive_account: CloudAccount,
    first: str,
) -> None:
    getattr(service, first)(onedrive_account)
    with pytest.raises(SyncAlreadyRunningError):
        service.sync_now(onedrive_account)
    with pytest.raises(SyncAlreadyRunningError):
        service.start(onedrive_account)
    assert len(onedrive.calls) == 1


# --- starting with the application ---------------------------------------------


def test_start_automatically_starts_only_flagged_profiles(
    service: SyncService,
    onedrive: FakeProvider,
    onedrive_account: CloudAccount,
    google_account: CloudAccount,
) -> None:
    now = datetime(2026, 11, 25, tzinfo=UTC)
    flagged = AccountProfile(
        account=onedrive_account, created_at=now, start_automatically=True
    )
    manual = AccountProfile(
        account=replace(onedrive_account, id=AccountId("onedrive-manual")),
        created_at=now,
        start_automatically=False,
    )
    broken = AccountProfile(
        account=google_account, created_at=now, start_automatically=True
    )

    failures = service.start_automatically([broken, manual, flagged])

    assert onedrive.calls == [("start", onedrive_account.id)]
    assert list(failures) == [google_account.id]
    assert isinstance(failures[google_account.id], EngineNotInstalledError)


def test_start_automatically_can_be_limited_to_some_services(
    service: SyncService, onedrive: FakeProvider, google_account: CloudAccount
) -> None:
    profile = AccountProfile(
        account=google_account,
        created_at=datetime(2026, 11, 25, tzinfo=UTC),
        start_automatically=True,
    )
    # Flagged, and its engine is missing: only the filter keeps it from failing.
    assert (
        service.start_automatically([profile], providers={ProviderType.ONEDRIVE}) == {}
    )
    assert service.start_automatically([profile]) != {}


# --- stopping ------------------------------------------------------------------


def test_active_and_stop_all(
    service: SyncService,
    onedrive: FakeProvider,
    onedrive_account: CloudAccount,
    google_account: CloudAccount,
) -> None:
    now = datetime(2026, 11, 25, tzinfo=UTC)
    running = AccountProfile(account=onedrive_account, created_at=now)
    idle = AccountProfile(account=google_account, created_at=now)
    service.start(onedrive_account)
    assert service.active([running, idle]) == [running]

    assert service.stop_all([running, idle]) == [running]
    assert onedrive.calls[-1] == ("stop", onedrive_account.id)
    assert service.active([running, idle]) == []
    assert service.stop_all([running, idle]) == []


def waiting_for_restart(account: CloudAccount) -> SyncStatus:
    """A continuous engine that ended unexpectedly, to be started again."""
    failed = SyncStatus(account_id=account.id, state=SyncState.STARTING).fail(
        "The OneDrive client stopped unexpectedly."
    )
    return replace(failed, restart_pending=True)


def test_stop_cancels_a_pending_restart(
    service: SyncService, onedrive: FakeProvider, onedrive_account: CloudAccount
) -> None:
    onedrive.set_status(waiting_for_restart(onedrive_account))
    service.stop(onedrive_account)
    assert onedrive.calls == [("stop", onedrive_account.id)]


def test_stop_leaves_an_ordinary_error_alone(
    service: SyncService, onedrive: FakeProvider, onedrive_account: CloudAccount
) -> None:
    onedrive.set_status(
        SyncStatus(account_id=onedrive_account.id, state=SyncState.STARTING).fail("x")
    )
    service.stop(onedrive_account)
    assert onedrive.calls == []


def test_stop_all_cancels_pending_restarts_without_waiting_for_them(
    service: SyncService,
    onedrive: FakeProvider,
    google_drive: FakeProvider,
    onedrive_account: CloudAccount,
    google_account: CloudAccount,
) -> None:
    now = datetime(2026, 12, 2, tzinfo=UTC)
    waiting = AccountProfile(account=onedrive_account, created_at=now)
    running = AccountProfile(account=google_account, created_at=now)
    onedrive.set_status(waiting_for_restart(onedrive_account))
    google_drive.set_status(
        SyncStatus(account_id=google_account.id, state=SyncState.SYNCING)
    )

    # Quitting waits only for engines that run; the restart is cancelled.
    assert service.stop_all([waiting, running]) == [running]
    assert onedrive.calls == [("stop", onedrive_account.id)]
    assert google_drive.calls[-1] == ("stop", google_account.id)
