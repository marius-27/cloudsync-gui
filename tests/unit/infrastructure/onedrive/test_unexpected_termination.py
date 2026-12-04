"""A continuous OneDrive client that ends unexpectedly is started again (D36).

``onedrive --monitor`` only ends when it is asked to: a crash, a kill or an
exit by itself leaves the account unsynchronized until the user notices.
The provider starts it again after a wait that grows with each failure in
a row, and stops trying when the user stops the account or the failure
needs the user. A client left running by a CloudSync GUI that ended
unexpectedly is asked to stop instead of blocking the account forever.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    RetryPolicy,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.onedrive import OneDriveInstance
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    LEFT_RUNNING,
    RESTARTING,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness

CYCLE_START = "Starting a sync with Microsoft OneDrive"
CYCLE_END = "Sync with Microsoft OneDrive is complete"
CRASHED = ProcessResult(exit_status=ExitStatus.CRASHED)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.start_sync(harness.account)
    return harness


def delays(harness: Harness) -> list[float]:
    return [delay for delay, _ in harness.scheduler.pending]


def monitor_runs(harness: Harness) -> int:
    return sum("--monitor" in run.spec.arguments for run in harness.runner.runs)


def test_a_crashed_monitor_is_started_again(harness: Harness) -> None:
    harness.runner.last.finish(CRASHED)

    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.restart_pending
    assert status.error_message == (
        f"The OneDrive client stopped unexpectedly. {RESTARTING}"
    )
    assert delays(harness) == [RetryPolicy().first_delay]

    harness.scheduler.run_all()
    assert monitor_runs(harness) == 2
    assert harness.state() is SyncState.STARTING
    assert not harness.status().restart_pending


def test_a_monitor_that_ends_by_itself_is_unexpected(harness: Harness) -> None:
    harness.runner.last.finish(
        ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
    )
    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.error_message == (
        f"The OneDrive client ended by itself. {RESTARTING}"
    )
    assert status.restart_pending


def test_the_wait_grows_and_a_completed_cycle_resets_it(harness: Harness) -> None:
    harness.runner.last.finish(CRASHED)
    harness.scheduler.run_all()
    harness.runner.last.finish(CRASHED)
    assert delays(harness) == [120]
    message = harness.status().error_message

    harness.scheduler.run_all()
    harness.runner.last.finish(CRASHED)
    assert delays(harness) == [240]
    # The same message each time: a notification is shown once, not per try.
    assert harness.status().error_message == message

    harness.scheduler.run_all()
    run = harness.runner.last
    run.emit(CYCLE_START)
    run.emit(CYCLE_END)  # it works again
    run.finish(CRASHED)
    assert delays(harness) == [60]


def test_stop_cancels_the_restart(harness: Harness) -> None:
    harness.runner.last.finish(CRASHED)
    harness.provider.stop_sync(harness.account)

    status = harness.status()
    assert status.state is SyncState.STOPPED
    assert not status.restart_pending
    assert status.error_message is None
    assert harness.scheduler.pending == []
    assert monitor_runs(harness) == 1


def test_a_monitor_stopped_by_the_user_is_not_started_again(
    harness: Harness,
) -> None:
    harness.provider.stop_sync(harness.account)
    harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert harness.state() is SyncState.STOPPED
    assert harness.scheduler.pending == []


def test_starting_again_by_hand_replaces_the_planned_restart(
    harness: Harness,
) -> None:
    harness.runner.last.finish(CRASHED)
    harness.scheduler.run_all()
    harness.runner.last.finish(CRASHED)  # second failure in a row: 120 s
    harness.provider.start_sync(harness.account)

    assert harness.scheduler.pending == []
    assert monitor_runs(harness) == 3
    harness.runner.last.finish(CRASHED)
    assert delays(harness) == [60]  # the user's start counts from zero


def test_a_late_timer_does_not_start_a_stopped_account(harness: Harness) -> None:
    harness.runner.last.finish(CRASHED)
    _, restart = harness.scheduler.pending[0]
    harness.provider.stop_sync(harness.account)
    restart()  # as if cancelling had come too late
    assert monitor_runs(harness) == 1
    assert harness.state() is SyncState.STOPPED


@pytest.mark.parametrize(
    "line",
    [
        "ERROR: Refresh token invalid, use --reauth to authorize the client",
        "A --resync is required to rebuild the local item database.",
    ],
)
def test_no_restart_when_the_user_is_needed(harness: Harness, line: str) -> None:
    run = harness.runner.last
    run.emit(line, OutputStream.STDERR)
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))

    status = harness.status()
    assert status.state is SyncState.ERROR
    assert not status.restart_pending
    assert harness.scheduler.pending == []


def test_a_single_run_is_not_started_again(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.sync_now(harness.account)
    harness.runner.last.finish(CRASHED)
    assert harness.state() is SyncState.ERROR
    assert not harness.status().restart_pending
    assert harness.scheduler.pending == []


def test_a_single_run_ends_the_supervision(harness: Harness) -> None:
    harness.runner.last.finish(CRASHED)
    harness.provider.sync_now(harness.account)
    assert harness.scheduler.pending == []
    harness.runner.last.finish(CRASHED)
    assert harness.scheduler.pending == []


def test_only_an_error_can_wait_for_a_restart() -> None:
    account = AccountId("a")
    for state in SyncState:
        if state is not SyncState.ERROR:
            with pytest.raises(DomainValidationError):
                SyncStatus(account_id=account, state=state, restart_pending=True)
    failed = SyncStatus(account_id=account, state=SyncState.STARTING).fail("x")
    waiting = replace(failed, restart_pending=True)
    assert not waiting.transition_to(SyncState.STARTING).restart_pending
    assert not waiting.transition_to(SyncState.STOPPED).restart_pending
    assert not waiting.is_active


# --- clients left running by an earlier session --------------------------------


def test_a_client_left_on_the_account_is_asked_to_stop(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    confdir = harness.store.config_dir(harness.account.id)
    harness.instances = [OneDriveInstance(4242, confdir)]

    harness.provider.start_sync(harness.account)

    assert harness.stopped == [4242]
    assert harness.runner.runs == []
    status = harness.status()
    assert status.error_message == f"{LEFT_RUNNING.format(pid=4242)} {RESTARTING}"
    assert status.restart_pending

    harness.instances = []  # it ended on SIGTERM
    harness.scheduler.run_all()
    assert monitor_runs(harness) == 1
    assert harness.state() is SyncState.STARTING


def test_a_client_on_another_configuration_is_left_alone(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    personal = tmp_path / "personal-onedrive"
    personal.mkdir()
    (personal / "config").write_text(f'sync_dir = "{tmp_path}"\n')
    harness.instances = [OneDriveInstance(77, personal)]

    harness.provider.start_sync(harness.account)

    assert harness.stopped == []  # the user's own client, not ours
    assert "overlaps" in (harness.status().error_message or "")


def test_the_left_client_is_looked_for_only_while_holding_the_lock(
    tmp_path: Path,
) -> None:
    first = Harness(tmp_path)
    first.sign_in()
    first.provider.start_sync(first.account)  # a living window holds the lock

    second = Harness(tmp_path)
    confdir = second.store.config_dir(second.account.id)
    second.instances = [OneDriveInstance(5151, confdir)]  # first's client
    second.provider.start_sync(second.account)

    assert second.stopped == []
    assert "another CloudSync GUI window" in (second.status().error_message or "")
