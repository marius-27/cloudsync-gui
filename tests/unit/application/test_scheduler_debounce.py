"""Local changes bring the next run forward to a quiet moment (debounce)."""

from datetime import timedelta

import pytest

from cloudsync_gui.domain.models import (
    DEFAULT_CHANGE_DELAY,
    DEFAULT_RUN_ECHO,
    SyncDirection,
)
from tests.unit.application.test_periodic_scheduler import NOW
from tests.unit.application.test_scheduler_watching import World


@pytest.fixture
def world() -> World:
    """Scheduled, first run over at NOW: the regular run is due at +600 s."""
    world = World()
    world.scheduler.enable(world.account)
    world.provider.finish(world.account)
    return world


def at(world: World, seconds: float) -> None:
    world.now = NOW + timedelta(seconds=seconds)


def change_at(world: World, seconds: float) -> None:
    at(world, seconds)
    world.scheduler.on_local_change(world.account.id)


def delays(world: World) -> list[float]:
    return [seconds for seconds, _ in world.timers.pending]


def test_a_change_is_sent_after_a_quiet_moment(world: World) -> None:
    change_at(world, 60)
    assert delays(world) == [DEFAULT_CHANGE_DELAY]
    assert world.scheduler.next_run_at(world.account.id) == NOW + timedelta(
        seconds=60 + DEFAULT_CHANGE_DELAY
    )

    world.timers.run_all()
    assert world.provider.runs == [world.account.id] * 2


def test_a_burst_of_changes_is_sent_in_one_run(world: World) -> None:
    for second in (60, 63, 70, 74):
        change_at(world, second)
    assert delays(world) == [DEFAULT_CHANGE_DELAY]  # only the last one counts
    assert world.scheduler.next_run_at(world.account.id) == NOW + timedelta(
        seconds=74 + DEFAULT_CHANGE_DELAY
    )
    world.timers.run_all()
    assert world.provider.runs == [world.account.id] * 2


def test_a_change_never_delays_the_regular_run(world: World) -> None:
    change_at(world, 590)
    assert delays(world) == [10.0]
    assert world.scheduler.next_run_at(world.account.id) == NOW + timedelta(seconds=600)


def test_after_a_change_run_the_interval_starts_again(world: World) -> None:
    change_at(world, 60)
    world.timers.run_all()
    at(world, 80)
    world.provider.finish(world.account)
    assert delays(world) == [600.0]
    assert world.scheduler.last_change_at(world.account.id) is None


def test_the_engines_own_writes_after_a_run_are_ignored(world: World) -> None:
    change_at(world, DEFAULT_RUN_ECHO - 0.5)
    assert delays(world) == [600.0]
    assert world.scheduler.last_change_at(world.account.id) is None

    change_at(world, DEFAULT_RUN_ECHO)
    assert delays(world) == [DEFAULT_CHANGE_DELAY]


def test_changes_during_a_run_plan_nothing(world: World) -> None:
    world.timers.run_all()  # the regular run starts
    change_at(world, 600)
    assert delays(world) == []


def test_a_run_forgets_the_changes_it_sends(world: World) -> None:
    change_at(world, 60)
    assert world.scheduler.last_change_at(world.account.id) is not None
    world.timers.run_all()
    assert world.scheduler.last_change_at(world.account.id) is None


def test_a_manual_run_replaces_the_change_run(world: World) -> None:
    change_at(world, 60)
    world.provider.sync_now(world.account)  # "Sync Now" from the window
    assert delays(world) == []
    assert world.scheduler.last_change_at(world.account.id) is None

    at(world, 70)
    world.provider.finish(world.account)
    assert delays(world) == [600.0]


def test_an_account_waiting_for_the_user_is_not_run_for_changes(
    world: World,
) -> None:
    world.timers.run_all()
    world.provider.finish(world.account, sign_in_required=True)
    change_at(world, 700)
    assert delays(world) == []
    assert world.provider.runs == [world.account.id] * 2


def test_a_change_after_a_failure_waits_no_longer_than_the_retry(
    world: World,
) -> None:
    world.timers.run_all()
    world.provider.finish(world.account, fail=True)  # retry due at +60 s
    change_at(world, 30)
    assert delays(world) == [DEFAULT_CHANGE_DELAY]
    change_at(world, 50)
    assert delays(world) == [10.0]


def test_download_only_accounts_ignore_changes(world: World) -> None:
    world.set_direction(SyncDirection.DOWNLOAD_ONLY)
    world.timers.run_all()
    world.provider.finish(world.account)  # no longer watched
    change_at(world, 60)
    assert delays(world) == [600.0]


def test_a_change_of_a_removed_account_disables_it(world: World) -> None:
    del world.saved[world.account.id]
    change_at(world, 60)
    assert not world.scheduler.is_scheduled(world.account.id)
    assert world.timers.pending == []
    assert world.watcher.watched == {}
