"""A file saved in a real folder plans a run after a quiet moment."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot

from cloudsync_gui.application.scheduling import PeriodicScheduler
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import DEFAULT_CHANGE_DELAY, DEFAULT_RUN_ECHO
from cloudsync_gui.infrastructure.watching import WatchdogChangeMonitor
from tests.fakes import FakeScheduler
from tests.unit.application.test_periodic_scheduler import (
    ScriptedProvider,
    make_account,
)


class Setup:
    def __init__(self, folder: Path) -> None:
        self.provider = ScriptedProvider()
        self.timers = FakeScheduler()
        account = make_account()
        self.account = replace(
            account, sync_target=replace(account.sync_target, local_path=folder)
        )
        self.monitor = WatchdogChangeMonitor(
            lambda account_id, by_user: self.scheduler.on_local_change(
                account_id, by_user
            )
        )
        self.scheduler = PeriodicScheduler(
            SyncService(lambda _: self.provider),
            {self.account.id: self.account}.get,
            schedule=self.timers,
            clock=lambda: datetime.now(UTC),
            watcher=self.monitor,
        )
        self.provider.listener.append(self.scheduler)

    def delays(self) -> list[float]:
        return [seconds for seconds, _ in self.timers.pending]


@pytest.fixture
def setup(tmp_path: Path) -> Iterator[Setup]:
    setup = Setup(tmp_path)
    yield setup
    setup.monitor.shutdown()


def test_a_saved_file_plans_a_run(qtbot: QtBot, setup: Setup, tmp_path: Path) -> None:
    setup.scheduler.enable(setup.account)
    # The engine's last writes, as rclone makes them, then the end of its run.
    partial = tmp_path / "downloaded.txt.1a2b3c4d.partial"
    partial.write_text("from the cloud")
    partial.rename(tmp_path / "downloaded.txt")
    setup.provider.finish(setup.account)
    qtbot.wait(500)
    assert setup.delays() == [600.0]  # its own writes planned nothing

    qtbot.wait(int(DEFAULT_RUN_ECHO * 1000))
    (tmp_path / "Documents").mkdir()
    (tmp_path / "Documents" / "letter.txt").write_text("written by the user")
    qtbot.waitUntil(lambda: setup.delays() != [600.0], timeout=5000)
    [delay] = setup.delays()
    assert DEFAULT_CHANGE_DELAY - 1 < delay <= DEFAULT_CHANGE_DELAY

    setup.timers.run_all()
    assert setup.provider.runs == [setup.account.id] * 2


def test_a_file_saved_during_a_run_is_sent_after_it(
    qtbot: QtBot, setup: Setup, tmp_path: Path
) -> None:
    setup.scheduler.enable(setup.account)  # a two-way run is going
    (tmp_path / "saved-meanwhile.txt").write_text("written during the run")
    qtbot.wait(500)  # reported while the run goes
    setup.provider.finish(setup.account)
    [delay] = setup.delays()
    assert delay < DEFAULT_CHANGE_DELAY  # not the interval (600 s)
