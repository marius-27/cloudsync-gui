"""The periodic scheduler, with a scripted provider and simulated time."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.application.errors import EngineNotInstalledError
from cloudsync_gui.application.scheduling import PeriodicScheduler
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from tests.fakes import FakeScheduler

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


class ScriptedProvider(CloudProvider):
    """Starts runs when asked; the test ends them. Reports every status."""

    def __init__(self) -> None:
        self.runs: list[AccountId] = []
        self.statuses: dict[AccountId, SyncStatus] = {}
        self.installed = True
        self.listener: list[PeriodicScheduler] = []

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.GOOGLE_DRIVE

    def check_engine(self) -> EngineInfo:
        return EngineInfo(name="rclone", installed=self.installed, version="v1.76.0")

    def start_sync(self, account: CloudAccount) -> None:
        self.sync_now(account)

    def sync_now(self, account: CloudAccount) -> None:
        self.runs.append(account.id)
        self._set(self.get_status(account).transition_to(SyncState.STARTING))

    def stop_sync(self, account: CloudAccount) -> None:
        self._set(SyncStatus(account_id=account.id))

    def get_status(self, account: CloudAccount) -> SyncStatus:
        return self.statuses.get(account.id, SyncStatus(account_id=account.id))

    def finish(self, account: CloudAccount, **failure: bool) -> None:
        """End the running run, successfully or with the given failure."""
        status = self.get_status(account)
        if failure or "fail" in failure:
            flags = {k: v for k, v in failure.items() if k != "fail"}
            self._set(status.fail("failed", **flags))
        else:
            self._set(SyncStatus(account_id=account.id, last_sync_at=NOW))

    def _set(self, status: SyncStatus) -> None:
        self.statuses[status.account_id] = status
        for scheduler in self.listener:
            scheduler.on_status(status)


def make_account(interval: int = 600) -> CloudAccount:
    return CloudAccount(
        id=AccountId("google-work"),
        display_name="Work",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(
            local_path=Path("/home/u/Drive"),
            remote_path=PurePosixPath("/"),
            direction=SyncDirection.BIDIRECTIONAL,
            interval_seconds=interval,
        ),
    )


class World:
    def __init__(self) -> None:
        self.provider = ScriptedProvider()
        self.timers = FakeScheduler()
        self.saved: dict[AccountId, CloudAccount] = {}
        self.scheduler = PeriodicScheduler(
            SyncService(lambda _: self.provider),
            self.saved.get,
            schedule=self.timers,
            clock=lambda: NOW,
        )
        self.provider.listener.append(self.scheduler)
        self.account = make_account()
        self.saved[self.account.id] = self.account

    def delays(self) -> list[float]:
        return [seconds for seconds, _ in self.timers.pending]


@pytest.fixture
def world() -> World:
    return World()


def test_enabling_runs_now_and_then_every_interval(world: World) -> None:
    world.scheduler.enable(world.account)
    assert world.provider.runs == [world.account.id]
    assert world.delays() == []  # nothing planned while a run is going

    world.provider.finish(world.account)
    assert world.delays() == [600.0]
    assert world.scheduler.next_run_at(world.account.id) == NOW.replace(minute=10)

    world.timers.run_all()
    assert world.provider.runs == [world.account.id] * 2
    world.provider.finish(world.account)
    assert world.delays() == [600.0]


def test_enabling_twice_changes_nothing(world: World) -> None:
    world.scheduler.enable(world.account)
    world.scheduler.enable(world.account)
    assert len(world.provider.runs) == 1


def test_a_first_run_that_cannot_start_is_reported_and_not_scheduled(
    world: World,
) -> None:
    world.provider.installed = False
    with pytest.raises(EngineNotInstalledError):
        world.scheduler.enable(world.account)
    assert not world.scheduler.is_scheduled(world.account.id)
    assert world.delays() == []


def test_disabling_cancels_the_next_run(world: World) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account)
    world.scheduler.disable(world.account.id)

    assert world.timers.cancelled == 1
    world.timers.run_all()
    assert len(world.provider.runs) == 1
    assert not world.scheduler.is_scheduled(world.account.id)


def test_a_manual_run_moves_the_next_scheduled_one(world: World) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account)
    assert world.delays() == [600.0]

    world.provider.sync_now(world.account)  # the user's "Sync Now"
    assert world.delays() == []  # the planned run is cancelled meanwhile
    world.provider.finish(world.account)
    assert world.delays() == [600.0]  # one interval after the manual run


@pytest.mark.parametrize("flag", ["sign_in_required", "reconciliation_required"])
def test_errors_for_the_user_pause_until_a_run_succeeds(
    world: World, flag: str
) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account, **{flag: True})

    assert world.delays() == []
    assert world.scheduler.is_waiting_for_user(world.account.id)
    assert world.scheduler.is_scheduled(world.account.id)

    # The user signs in or confirms, then synchronizes: the schedule resumes.
    world.provider.sync_now(world.account)
    world.provider.finish(world.account)
    assert world.delays() == [600.0]
    assert not world.scheduler.is_waiting_for_user(world.account.id)


def test_other_failures_try_again_later(world: World) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account, fail=True)
    assert len(world.delays()) == 1
    assert not world.scheduler.is_waiting_for_user(world.account.id)


def test_failure_while_starting_is_followed(world: World) -> None:
    # Providers can fail before sync_now returns (e.g. a missing folder).
    def fail_at_once(account: CloudAccount) -> None:
        world.provider.runs.append(account.id)
        status = world.provider.get_status(account).transition_to(SyncState.STARTING)
        world.provider._set(status)
        world.provider._set(status.fail("no folder"))

    world.provider.sync_now = fail_at_once  # type: ignore[method-assign]
    world.scheduler.enable(world.account)
    assert len(world.delays()) == 1

    # The failed run counts as over: a manual run now cancels the planned one.
    del world.provider.sync_now
    world.provider.sync_now(world.account)
    assert world.delays() == []


def test_changed_settings_apply_to_the_next_plan(world: World) -> None:
    world.scheduler.enable(world.account)
    world.saved[world.account.id] = replace(
        world.account,
        sync_target=replace(world.account.sync_target, interval_seconds=1800),
    )
    world.provider.finish(world.account)
    assert world.delays() == [1800.0]


def test_a_removed_account_is_never_synchronized_again(world: World) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account)
    del world.saved[world.account.id]

    world.timers.run_all()

    assert len(world.provider.runs) == 1
    assert not world.scheduler.is_scheduled(world.account.id)


def test_a_run_already_going_at_the_planned_time_is_waited_for(
    world: World,
) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account)
    # Started outside the scheduler's view, e.g. by another use case.
    world.provider.statuses[world.account.id] = SyncStatus(
        account_id=world.account.id, state=SyncState.SYNCING
    )

    world.timers.run_all()

    assert len(world.provider.runs) == 1
    world.provider.finish(world.account)
    assert world.delays() == [600.0]


def test_unscheduled_accounts_are_ignored(world: World) -> None:
    world.provider.sync_now(world.account)
    world.provider.finish(world.account)
    assert world.delays() == []


def test_disable_all(world: World) -> None:
    other = replace(world.account, id=AccountId("google-home"))
    world.saved[other.id] = other
    world.scheduler.enable(world.account)
    world.scheduler.enable(other)
    world.provider.finish(world.account)
    world.provider.finish(other)
    assert world.scheduler.scheduled() == [world.account.id, other.id]

    world.scheduler.disable_all()

    assert world.scheduler.scheduled() == []
    assert world.timers.pending == []
