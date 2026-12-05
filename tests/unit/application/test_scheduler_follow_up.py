"""A change the user makes during a run is sent soon after it, not later."""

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
    """A two-way account whose first run started at NOW and still goes."""
    world = World()
    world.scheduler.enable(world.account)
    return world


def at(world: World, seconds: float) -> None:
    world.now = NOW + timedelta(seconds=seconds)


def change_at(world: World, seconds: float, *, by_user: bool) -> None:
    at(world, seconds)
    world.scheduler.on_local_change(world.account.id, by_user)


def finish_at(world: World, seconds: float, **failure: bool) -> None:
    at(world, seconds)
    world.provider.finish(world.account, **failure)


def delays(world: World) -> list[float]:
    return [seconds for seconds, _ in world.timers.pending]


def test_a_users_change_during_a_run_is_sent_after_it(world: World) -> None:
    change_at(world, 28, by_user=True)  # e.g. a document saved
    assert delays(world) == []  # nothing while the run goes
    finish_at(world, 30)
    assert delays(world) == [13.0]  # 15 s after the change, not 10 min

    world.timers.run_all()
    assert world.provider.runs == [world.account.id] * 2


def test_a_change_long_before_the_end_is_sent_right_away(world: World) -> None:
    change_at(world, 5, by_user=True)
    finish_at(world, 120)
    assert delays(world) == [0.0]


def test_a_burst_during_a_run_counts_from_its_last_change(world: World) -> None:
    for second in (20, 24, 29):
        change_at(world, second, by_user=True)
    finish_at(world, 30)
    assert delays(world) == [29 + DEFAULT_CHANGE_DELAY - 30]


def test_the_engines_own_writes_during_a_two_way_run_are_ignored(
    world: World,
) -> None:
    change_at(world, 10, by_user=False)  # a download, a deletion…
    finish_at(world, 30)
    assert delays(world) == [600.0]


def test_upload_only_runs_never_write_locally(world: World) -> None:
    world.set_direction(SyncDirection.UPLOAD_ONLY)
    change_at(world, 10, by_user=False)  # e.g. a file deleted by the user
    finish_at(world, 30)
    assert delays(world) == [0.0]


def test_a_users_change_right_after_a_run_is_not_its_echo(world: World) -> None:
    finish_at(world, 30)
    change_at(world, 30 + DEFAULT_RUN_ECHO / 2, by_user=True)
    assert delays(world) == [DEFAULT_CHANGE_DELAY]


def test_after_a_failed_run_the_change_is_still_sent_soon(world: World) -> None:
    change_at(world, 28, by_user=True)
    finish_at(world, 30, fail=True)  # retry due in 60 s
    assert delays(world) == [13.0]


def test_no_follow_up_while_the_account_waits_for_the_user(world: World) -> None:
    change_at(world, 28, by_user=True)
    finish_at(world, 30, fail=True, sign_in_required=True)
    assert delays(world) == []


def test_the_follow_up_sends_the_change_only_once(world: World) -> None:
    change_at(world, 28, by_user=True)
    finish_at(world, 30)
    world.timers.run_all()  # the follow-up run
    finish_at(world, 50)
    assert delays(world) == [600.0]


def test_an_account_removed_during_its_run_is_not_followed_up(
    world: World,
) -> None:
    change_at(world, 28, by_user=True)
    del world.saved[world.account.id]
    finish_at(world, 30)
    assert delays(world) == []
    assert not world.scheduler.is_scheduled(world.account.id)
