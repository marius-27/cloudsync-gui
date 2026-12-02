"""Continuous OneDrive synchronization: monitor cycles and changes between them."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import SyncState
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.onedrive import (
    OneDriveEvent,
    classify_line,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import QUIET_PERIOD
from tests.unit.infrastructure.onedrive.test_provider import START, Harness

CYCLE_START = "Starting a sync with Microsoft OneDrive"
CYCLE_END = "Sync with Microsoft OneDrive is complete"


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.start_sync(harness.account)
    run = harness.runner.last
    run.emit(CYCLE_START)
    run.emit(CYCLE_END)
    assert harness.state() is SyncState.IDLE
    return harness


@pytest.mark.parametrize(
    "line",
    [
        # Line beginnings verbatim from the onedrive v2.5.12 binary.
        "[M] Local file changed: Documents/report.docx",
        "[M] New local file added: notes.txt",
        "[M] Local item deleted: old.txt",
        "Uploading modified file: Documents/report.docx ... done",
        "Downloading file: Pictures/cat.jpg ... done",
        "Deleting local file: Pictures/old.jpg",
        "Deleting online file from Microsoft OneDrive: tmp.txt",
        "  Uploading new file: indented.txt ... done",
    ],
)
def test_transfers_and_local_changes_are_activity(line: str) -> None:
    assert classify_line(line) is OneDriveEvent.ACTIVITY


@pytest.mark.parametrize(
    "line",
    [
        "Monitoring directory: Documents",
        "Moving online deleted files to configured local Recycle Bin",
        "Fetching items from the OneDrive API for Drive ID: abc",
    ],
)
def test_other_lines_are_not_activity(line: str) -> None:
    assert classify_line(line) is None


def test_the_client_is_asked_to_report_every_cycle(harness: Harness) -> None:
    config = (harness.store.config_dir(harness.account.id) / "config").read_text()
    assert 'monitor_log_frequency = "1"' in config


def test_change_between_cycles_is_up_to_date_once_quiet(harness: Harness) -> None:
    run = harness.runner.last
    run.emit("[M] Local file changed: report.docx")
    assert harness.state() is SyncState.SYNCING
    run.emit("Uploading modified file: report.docx ... done")
    assert [delay for delay, _ in harness.scheduler.pending] == [QUIET_PERIOD]
    assert harness.scheduler.cancelled == 1  # restarted by the second line

    harness.scheduler.run_all()
    status = harness.status()
    assert status.state is SyncState.IDLE
    assert status.last_sync_at is not None and status.last_sync_at > START


def test_activity_inside_a_reported_cycle_waits_for_its_end(harness: Harness) -> None:
    run = harness.runner.last
    run.emit(CYCLE_START)
    run.emit("Downloading file: big.iso ... done")
    assert harness.scheduler.pending == []
    assert harness.state() is SyncState.SYNCING
    run.emit(CYCLE_END)
    assert harness.state() is SyncState.IDLE


def test_cycle_end_cancels_the_quiet_wait(harness: Harness) -> None:
    run = harness.runner.last
    run.emit("[M] New local file added: a.txt")
    run.emit(CYCLE_START)
    assert harness.scheduler.pending == []
    run.emit(CYCLE_END)
    assert harness.state() is SyncState.IDLE


def test_quiet_wait_ends_with_the_process(harness: Harness) -> None:
    run = harness.runner.last
    run.emit("[M] Local item deleted: x.txt")
    run.finish(ProcessResult(exit_status=ExitStatus.CRASHED))
    # Only the restart of the crashed monitor is planned (D36).
    assert [delay for delay, _ in harness.scheduler.pending] == [60]
    assert harness.state() is SyncState.ERROR


def test_a_late_quiet_timer_changes_nothing(harness: Harness) -> None:
    run = harness.runner.last
    run.emit("[M] Local item deleted: x.txt")
    timers = list(harness.scheduler.pending)
    harness.provider.stop_sync(harness.account)
    run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    for _, callback in timers:
        callback()
    assert harness.state() is SyncState.STOPPED
