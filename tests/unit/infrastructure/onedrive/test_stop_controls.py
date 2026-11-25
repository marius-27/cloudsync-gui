"""Stopping OneDrive synchronizations, one or all, cleanly."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import SyncState
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    STOP_GRACE_PERIOD,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    return harness


@pytest.mark.parametrize("command", ["start_sync", "sync_now"])
def test_stop_asks_the_client_to_finish_cleanly(harness: Harness, command: str) -> None:
    getattr(harness.provider, command)(harness.account)
    harness.provider.stop_sync(harness.account)
    assert harness.state() is SyncState.STOPPING
    assert harness.runner.last.handle.stop_requests == [STOP_GRACE_PERIOD]

    harness.runner.last.finish(
        ProcessResult(exit_status=ExitStatus.STOPPED, exit_code=0)
    )
    assert harness.state() is SyncState.STOPPED


def test_grace_period_is_long_enough_to_save_state() -> None:
    assert STOP_GRACE_PERIOD >= 30


def test_a_killed_client_still_ends_stopped(harness: Harness) -> None:
    harness.provider.start_sync(harness.account)
    harness.provider.stop_sync(harness.account)
    harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert harness.state() is SyncState.STOPPED
    assert harness.status().error_message is None


def test_stopping_twice_or_when_idle_does_nothing(harness: Harness) -> None:
    harness.provider.stop_sync(harness.account)
    assert harness.runner.runs == []
    harness.provider.start_sync(harness.account)
    harness.provider.stop_sync(harness.account)
    harness.provider.stop_sync(harness.account)
    assert len(harness.runner.last.handle.stop_requests) == 1
