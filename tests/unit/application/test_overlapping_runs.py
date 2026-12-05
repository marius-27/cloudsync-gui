"""Never two runs on the same files, whichever accounts or engines."""

from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.application.errors import (
    OverlappingSyncError,
    SyncAlreadyRunningError,
)
from cloudsync_gui.application.scheduling import PeriodicScheduler
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import AccountId, CloudAccount, ProviderType
from tests.fakes import FakeProvider, FakeReconcilingProvider, FakeScheduler
from tests.unit.application.test_periodic_scheduler import (
    NOW,
    ScriptedProvider,
    make_account,
)


def in_folder(account: CloudAccount, folder: str, name: str) -> CloudAccount:
    return replace(
        account,
        id=AccountId(name),
        display_name=name.title(),
        sync_target=replace(account.sync_target, local_path=Path(folder)),
    )


class Accounts:
    def __init__(self, google_account: CloudAccount) -> None:
        self.onedrive = FakeProvider(ProviderType.ONEDRIVE)
        self.google = FakeReconcilingProvider(ProviderType.GOOGLE_DRIVE)
        self.work = in_folder(google_account, "/home/u/Drive", "work")
        self.inside = in_folder(google_account, "/home/u/Drive/Team", "inside")
        self.sibling = in_folder(google_account, "/home/u/Drive 2", "sibling")
        self.personal = replace(
            in_folder(google_account, "/home/u", "personal"),
            provider=ProviderType.ONEDRIVE,
        )
        self.saved = [self.work, self.inside, self.sibling, self.personal]
        providers = {
            ProviderType.ONEDRIVE: self.onedrive,
            ProviderType.GOOGLE_DRIVE: self.google,
        }
        self.sync = SyncService(providers.__getitem__, accounts=lambda: self.saved)


@pytest.fixture
def accounts(google_account: CloudAccount) -> Accounts:
    return Accounts(google_account)


def test_a_folder_inside_a_running_one_is_refused(accounts: Accounts) -> None:
    accounts.sync.sync_now(accounts.work)
    with pytest.raises(OverlappingSyncError, match="'Work' is synchronizing"):
        accounts.sync.sync_now(accounts.inside)
    assert ("sync_now", accounts.inside.id) not in accounts.google.calls


def test_a_folder_around_a_running_one_is_refused(accounts: Accounts) -> None:
    accounts.sync.sync_now(accounts.inside)
    with pytest.raises(OverlappingSyncError):
        accounts.sync.sync_now(accounts.work)


def test_different_engines_on_the_same_files_are_refused(accounts: Accounts) -> None:
    accounts.sync.start(accounts.personal)  # OneDrive, continuously, on ~
    with pytest.raises(OverlappingSyncError):
        accounts.sync.sync_now(accounts.work)
    with pytest.raises(OverlappingSyncError):
        accounts.sync.reconcile(accounts.work, confirmed=True)
    with pytest.raises(OverlappingSyncError):
        accounts.sync.start(accounts.work)


def test_separate_folders_run_side_by_side(accounts: Accounts) -> None:
    accounts.sync.sync_now(accounts.work)
    accounts.sync.sync_now(accounts.sibling)  # "Drive 2" is not in "Drive"
    assert ("sync_now", accounts.sibling.id) in accounts.google.calls


def test_overlapping_accounts_run_one_after_the_other(accounts: Accounts) -> None:
    accounts.sync.sync_now(accounts.work)
    accounts.sync.stop(accounts.work)
    accounts.sync.sync_now(accounts.inside)
    assert ("sync_now", accounts.inside.id) in accounts.google.calls


def test_the_account_itself_is_still_reported_as_running(
    accounts: Accounts,
) -> None:
    accounts.sync.sync_now(accounts.work)
    with pytest.raises(SyncAlreadyRunningError):
        accounts.sync.sync_now(accounts.work)


def test_what_overlaps_is_decided_by_the_given_rule(
    accounts: Accounts,
) -> None:
    compared: list[tuple[Path, Path]] = []

    def never(first: Path, second: Path) -> bool:
        compared.append((first, second))
        return False

    sync = SyncService(
        lambda _: accounts.google,
        accounts=lambda: accounts.saved,
        folders_overlap=never,
    )
    sync.sync_now(accounts.work)
    sync.sync_now(accounts.inside)
    assert (Path("/home/u/Drive/Team"), Path("/home/u/Drive")) in compared


def test_without_saved_accounts_nothing_is_compared(
    google_account: CloudAccount,
) -> None:
    provider = FakeProvider(ProviderType.GOOGLE_DRIVE)
    SyncService(lambda _: provider).sync_now(google_account)
    assert provider.calls == [("sync_now", google_account.id)]


class Scheduled:
    """Two Google accounts on nested folders, one of them scheduled."""

    def __init__(self) -> None:
        self.provider = ScriptedProvider()
        self.timers = FakeScheduler()
        base = make_account()
        self.work = base
        self.inside = in_folder(base, "/home/u/Drive/Team", "inside")
        saved = {self.work.id: self.work, self.inside.id: self.inside}
        self.sync = SyncService(
            lambda _: self.provider, accounts=lambda: list(saved.values())
        )
        self.scheduler = PeriodicScheduler(
            self.sync, saved.get, schedule=self.timers, clock=lambda: NOW
        )
        self.provider.listener.append(self.scheduler)


def test_a_scheduled_run_waits_while_an_overlapping_one_runs() -> None:
    world = Scheduled()
    world.scheduler.enable(world.work)
    world.provider.finish(world.work)
    world.sync.sync_now(world.inside)  # e.g. "Sync Now" on the other account

    world.timers.run_all()  # the planned run of "work" comes due
    assert world.provider.runs == [world.work.id, world.inside.id]
    # Refused, so tried again soon (the first retry delay), not in 10 min.
    assert [seconds for seconds, _ in world.timers.pending] == [60.0]
    assert world.scheduler.is_scheduled(world.work.id)


def test_enabling_next_to_an_overlapping_run_is_refused() -> None:
    world = Scheduled()
    world.sync.sync_now(world.inside)
    with pytest.raises(OverlappingSyncError):
        world.scheduler.enable(world.work)
    assert not world.scheduler.is_scheduled(world.work.id)
