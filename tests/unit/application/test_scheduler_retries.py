"""Failed runs are tried again sooner, waiting longer after each failure."""

import pytest

from cloudsync_gui.domain.models import AccountId
from tests.unit.application.test_periodic_scheduler import World, make_account


@pytest.fixture
def world() -> World:
    """An account checking the cloud every hour."""
    world = World()
    world.account = make_account(interval=3600)
    world.saved[world.account.id] = world.account
    world.scheduler.enable(world.account)
    return world


def fail_and_retry(world: World) -> float:
    """End the current run with an error; the retry delay, then start it."""
    world.provider.finish(world.account, fail=True)
    [delay] = world.delays()
    world.timers.run_all()
    return delay


def test_each_failure_in_a_row_doubles_the_wait(world: World) -> None:
    delays = [fail_and_retry(world) for _ in range(7)]
    assert delays == [60, 120, 240, 480, 960, 1800, 1800]  # at most 30 min
    assert world.scheduler.failures(world.account.id) == 7


def test_a_retry_is_never_later_than_the_interval() -> None:
    world = World()  # every 10 minutes
    world.scheduler.enable(world.account)
    delays = [fail_and_retry(world) for _ in range(6)]
    assert delays == [60, 120, 240, 480, 600, 600]


def test_a_successful_run_returns_to_the_interval(world: World) -> None:
    fail_and_retry(world)
    fail_and_retry(world)
    world.provider.finish(world.account)
    assert world.delays() == [3600]
    assert world.scheduler.failures(world.account.id) == 0

    world.timers.run_all()
    assert fail_and_retry(world) == 60  # a new series starts from the beginning


def test_a_manual_run_that_succeeds_ends_the_backoff(world: World) -> None:
    fail_and_retry(world)
    world.provider.finish(world.account, fail=True)  # retry planned at +120 s
    world.provider.sync_now(world.account)  # "Sync Now"
    world.provider.finish(world.account)
    assert world.delays() == [3600]


def test_a_manual_run_that_fails_counts_too(world: World) -> None:
    world.provider.finish(world.account, fail=True)
    world.provider.sync_now(world.account)
    world.provider.finish(world.account, fail=True)
    assert world.delays() == [120]


def test_runs_that_cannot_start_are_backed_off_too(world: World) -> None:
    world.provider.finish(world.account)
    world.provider.installed = False  # e.g. rclone uninstalled meanwhile
    delays = []
    for _ in range(3):
        world.timers.run_all()
        [delay] = world.delays()
        delays.append(delay)
    assert delays == [60, 120, 240]
    assert world.provider.runs == [world.account.id]  # never started

    world.provider.installed = True
    world.timers.run_all()
    world.provider.finish(world.account)
    assert world.delays() == [3600]


def test_waiting_for_the_user_is_not_retried(world: World) -> None:
    world.provider.finish(world.account, fail=True, sign_in_required=True)
    assert world.delays() == []

    # Signed in again, the user's run succeeds: the interval is back.
    world.provider.sync_now(world.account)
    world.provider.finish(world.account)
    assert world.delays() == [3600]
    assert world.scheduler.failures(world.account.id) == 0


def test_enabling_again_starts_without_failures(world: World) -> None:
    fail_and_retry(world)
    world.provider.finish(world.account, fail=True)
    world.scheduler.disable(world.account.id)
    assert world.scheduler.failures(world.account.id) == 0

    world.scheduler.enable(world.account)
    assert fail_and_retry(world) == 60


def test_unscheduled_accounts_have_no_failures(world: World) -> None:
    assert world.scheduler.failures(AccountId("unknown")) == 0
