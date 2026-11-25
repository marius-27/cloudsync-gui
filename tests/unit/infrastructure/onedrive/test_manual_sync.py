"""One manual OneDrive synchronization (``onedrive --sync``), and resync requests."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import SyncState
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import is_resync_request
from cloudsync_gui.infrastructure.providers.onedrive.provider import RESYNC_REQUIRED
from tests.unit.infrastructure.onedrive.test_provider import START, Harness


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    return harness


def test_runs_one_sync_with_the_accounts_own_configuration(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    confdir = harness.store.config_dir(harness.account.id)
    assert list(harness.runner.last.spec.arguments) == [
        "--confdir",
        str(confdir),
        "--sync",
        "--verbose",
    ]
    assert "--monitor" not in harness.runner.last.spec.arguments
    assert harness.state() is SyncState.STARTING


def test_a_successful_run_ends_stopped_with_its_time(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    run = harness.runner.last
    run.emit("Starting a sync with Microsoft OneDrive")
    assert harness.state() is SyncState.SYNCING
    run.emit("Sync with Microsoft OneDrive is complete")
    assert harness.state() is SyncState.IDLE
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))

    status = harness.status()
    assert status.state is SyncState.STOPPED
    assert status.last_sync_at == START
    assert [change.state for change in harness.changes] == [
        SyncState.STARTING,
        SyncState.SYNCING,
        SyncState.IDLE,
        SyncState.STOPPED,
    ]


def test_not_signed_in_starts_nothing(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.provider.sync_now(harness.account)
    assert harness.runner.runs == []
    assert harness.status().sign_in_required


def test_no_second_run_while_one_is_active(harness: Harness) -> None:
    harness.provider.start_sync(harness.account)
    harness.provider.sync_now(harness.account)
    assert len(harness.runner.runs) == 1
    assert "--monitor" in harness.runner.last.spec.arguments


def test_can_run_again_after_it_ended(harness: Harness) -> None:
    for _ in range(2):
        harness.provider.sync_now(harness.account)
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
        )
    assert len(harness.runner.runs) == 2


# --- resync requests ------------------------------------------------------------

REQUESTS = [
    # Verbatim from the onedrive v2.5.12 binary.
    "An application configuration change has been detected where a --resync is "
    "required",
    "An application cache state issue has been detected where a --resync is required",
    "A --resync is required to rebuild the local item database.",
    "ERROR: A database consistency issue has been caught. A --resync is needed to "
    "rebuild the database.",
]


@pytest.mark.parametrize("line", REQUESTS)
def test_resync_requests_are_recognised(line: str) -> None:
    assert is_resync_request(line)


@pytest.mark.parametrize(
    "line",
    [
        "Application configuration file has been updated, checking if --resync needed",
        "Sync with Microsoft OneDrive is complete",
    ],
)
def test_ordinary_lines_are_not_resync_requests(line: str) -> None:
    assert not is_resync_request(line)


@pytest.mark.parametrize("command", ["sync_now", "start_sync"])
def test_resync_request_is_explained_and_never_run(
    harness: Harness, command: str
) -> None:
    getattr(harness.provider, command)(harness.account)
    run = harness.runner.last
    run.emit(REQUESTS[0], OutputStream.STDERR)
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.error_message == RESYNC_REQUIRED
    assert not status.sign_in_required
    assert all("--resync" not in r.spec.arguments for r in harness.runner.runs)
    assert len(harness.runner.runs) == 1
