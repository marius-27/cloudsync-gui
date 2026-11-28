"""The periodic scheduler watches folders whose local changes are sent."""

from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.application.errors import EngineNotInstalledError
from cloudsync_gui.application.scheduling import PeriodicScheduler
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import AccountId, CloudAccount, SyncDirection
from tests.fakes import FakeScheduler
from tests.unit.application.test_periodic_scheduler import (
    NOW,
    ScriptedProvider,
    make_account,
)


class FakeWatcher:
    """Records what is watched; folders listed in ``broken`` cannot be."""

    def __init__(self) -> None:
        self.watched: dict[AccountId, Path] = {}
        self.broken: set[Path] = set()
        self.attempts = 0

    def watch(self, account_id: AccountId, folder: Path) -> bool:
        self.attempts += 1
        self.watched.pop(account_id, None)
        if folder in self.broken:
            return False
        self.watched[account_id] = folder
        return True

    def unwatch(self, account_id: AccountId) -> None:
        self.watched.pop(account_id, None)


class World:
    def __init__(self) -> None:
        self.provider = ScriptedProvider()
        self.timers = FakeScheduler()
        self.watcher = FakeWatcher()
        self.saved: dict[AccountId, CloudAccount] = {}
        self.now = NOW
        self.scheduler = PeriodicScheduler(
            SyncService(lambda _: self.provider),
            self.saved.get,
            schedule=self.timers,
            clock=lambda: self.now,
            watcher=self.watcher,
        )
        self.provider.listener.append(self.scheduler)
        self.account = make_account()
        self.saved[self.account.id] = self.account

    def set_direction(self, direction: SyncDirection) -> None:
        self.saved[self.account.id] = replace(
            self.account,
            sync_target=replace(self.account.sync_target, direction=direction),
        )

    def run_once(self) -> None:
        """Finish the current run, then start the next planned one."""
        self.provider.finish(self.account)
        self.timers.run_all()


@pytest.fixture
def world() -> World:
    return World()


@pytest.mark.parametrize(
    "direction", [SyncDirection.BIDIRECTIONAL, SyncDirection.UPLOAD_ONLY]
)
def test_folders_whose_changes_are_sent_are_watched(
    world: World, direction: SyncDirection
) -> None:
    world.set_direction(direction)
    world.scheduler.enable(world.saved[world.account.id])
    assert world.watcher.watched == {world.account.id: Path("/home/u/Drive")}
    assert world.scheduler.is_watching(world.account.id)


def test_download_only_folders_are_not_watched(world: World) -> None:
    world.set_direction(SyncDirection.DOWNLOAD_ONLY)
    world.scheduler.enable(world.saved[world.account.id])
    assert world.watcher.watched == {}
    assert not world.scheduler.is_watching(world.account.id)


def test_disabling_stops_watching(world: World) -> None:
    world.scheduler.enable(world.account)
    world.scheduler.disable(world.account.id)
    assert world.watcher.watched == {}


def test_a_first_run_that_cannot_start_watches_nothing(world: World) -> None:
    world.provider.installed = False
    with pytest.raises(EngineNotInstalledError):
        world.scheduler.enable(world.account)
    assert world.watcher.watched == {}


def test_a_changed_direction_starts_or_stops_watching(world: World) -> None:
    world.scheduler.enable(world.account)

    world.set_direction(SyncDirection.DOWNLOAD_ONLY)
    world.run_once()
    assert world.watcher.watched == {}

    world.set_direction(SyncDirection.BIDIRECTIONAL)
    world.run_once()
    assert world.watcher.watched == {world.account.id: Path("/home/u/Drive")}


def test_a_folder_that_cannot_be_watched_is_tried_again(world: World) -> None:
    world.watcher.broken.add(Path("/home/u/Drive"))
    world.scheduler.enable(world.account)
    assert not world.scheduler.is_watching(world.account.id)
    # Still synchronized at its interval.
    world.provider.finish(world.account)
    assert [seconds for seconds, _ in world.timers.pending] == [600.0]

    world.watcher.broken.clear()  # e.g. the drive was mounted meanwhile
    world.timers.run_all()
    world.provider.finish(world.account)
    assert world.scheduler.is_watching(world.account.id)


def test_a_watched_folder_is_not_watched_again_at_every_run(world: World) -> None:
    world.scheduler.enable(world.account)
    world.run_once()
    world.run_once()
    assert world.watcher.attempts == 1


def test_a_removed_account_stops_being_watched(world: World) -> None:
    world.scheduler.enable(world.account)
    del world.saved[world.account.id]
    world.provider.finish(world.account)
    assert world.watcher.watched == {}
    assert not world.scheduler.is_scheduled(world.account.id)


def test_local_changes_between_runs_are_recorded(world: World) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account)
    assert world.scheduler.last_change_at(world.account.id) is None

    world.now = NOW.replace(minute=3)
    world.scheduler.on_local_change(world.account.id)
    assert world.scheduler.last_change_at(world.account.id) == world.now


def test_changes_during_a_run_are_not_recorded(world: World) -> None:
    """They are mostly the engine's own downloads."""
    world.scheduler.enable(world.account)
    world.scheduler.on_local_change(world.account.id)
    assert world.scheduler.last_change_at(world.account.id) is None


def test_changes_of_unwatched_accounts_are_ignored(world: World) -> None:
    world.scheduler.on_local_change(world.account.id)  # not scheduled

    world.set_direction(SyncDirection.DOWNLOAD_ONLY)
    world.scheduler.enable(world.saved[world.account.id])
    world.provider.finish(world.account)
    world.scheduler.on_local_change(world.account.id)
    assert world.scheduler.last_change_at(world.account.id) is None


def test_stopping_to_watch_forgets_the_last_change(world: World) -> None:
    world.scheduler.enable(world.account)
    world.provider.finish(world.account)
    world.scheduler.on_local_change(world.account.id)

    world.set_direction(SyncDirection.DOWNLOAD_ONLY)
    world.timers.run_all()
    world.provider.finish(world.account)
    assert world.scheduler.last_change_at(world.account.id) is None


def test_no_watcher_means_interval_only(world: World) -> None:
    scheduler = PeriodicScheduler(
        SyncService(lambda _: world.provider),
        world.saved.get,
        schedule=world.timers,
        clock=lambda: NOW,
    )
    scheduler.enable(world.account)
    assert not scheduler.is_watching(world.account.id)


def test_an_account_waiting_its_turn_is_already_watched(world: World) -> None:
    world.scheduler.enable(world.account, wait_turn=True)
    assert world.provider.runs == []  # its turn has not come yet
    assert world.watcher.watched == {world.account.id: Path("/home/u/Drive")}
