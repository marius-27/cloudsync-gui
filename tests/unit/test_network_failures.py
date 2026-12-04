"""An unreachable service is told apart, shown calmly, and retried (D36)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from PySide6.QtNetwork import QNetworkInformation

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import AccountId, SyncState, SyncStatus
from cloudsync_gui.domain.models.scheduling import needs_the_user
from cloudsync_gui.infrastructure.network import NetworkWatcher
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    is_authentication_failure as rclone_auth_failure,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    is_network_failure as rclone_offline,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    OFFLINE as GOOGLE_OFFLINE,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    SIGN_IN_EXPIRED as GOOGLE_SIGN_IN_EXPIRED,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    is_authentication_failure as onedrive_auth_failure,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    is_network_failure as onedrive_offline,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    is_network_restored,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    OFFLINE as ONEDRIVE_MESSAGE,
)
from tests.unit.application.test_periodic_scheduler import World, make_account
from tests.unit.infrastructure.google_drive.test_download import (
    signed_in_downloader,
)
from tests.unit.infrastructure.google_drive.test_provider import (
    Harness as DriveHarness,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness

Reachability = QNetworkInformation.Reachability
ACCOUNT = AccountId("a")

# --- the domain ---------------------------------------------------------------


def test_a_stopped_account_is_never_offline() -> None:
    for state in (SyncState.STOPPED, SyncState.STOPPING):
        with pytest.raises(DomainValidationError):
            SyncStatus(account_id=ACCOUNT, state=state, offline=True)


def test_offline_failure_and_running_offline() -> None:
    running = SyncStatus(account_id=ACCOUNT, state=SyncState.IDLE)
    failed = running.fail("unreachable", offline=True)
    assert failed.offline and failed.state is SyncState.ERROR
    assert not needs_the_user(failed)  # it is retried

    restarted = failed.transition_to(SyncState.STARTING)
    assert restarted.offline  # still unknown until the engine says more
    assert not restarted.transition_to(SyncState.STOPPING).offline

    monitoring = SyncStatus(account_id=ACCOUNT, state=SyncState.SYNCING, offline=True)
    assert not monitoring.finish_sync(datetime(2026, 12, 2, tzinfo=UTC)).offline


# --- the engines' messages ------------------------------------------------------

RCLONE_LINES = [
    # Seen with rclone v1.76.0 and the network cut off (unshare -rn).
    'CRITICAL: Failed to create file system for "gd:": couldn\'t find root '
    'directory ID: Get "https://www.googleapis.com/drive/v3/files/root?alt=json": '
    'couldn\'t fetch token: Post "https://oauth2.googleapis.com/token": dial tcp '
    "[2a00:1450:4001:c21::5f]:443: connect: cannot assign requested address",
    "ERROR : Attempt 1/3 failed with 1 errors and: Get "
    '"https://www.googleapis.com/drive/v3/files": dial tcp: lookup '
    "www.googleapis.com: no such host",
    "Failed to sync: connect: network is unreachable",
]

ONEDRIVE_LINES = [
    # Seen with onedrive v2.5.12 --sync and the network cut off (exit code 1).
    "Cannot connect to the Microsoft OneDrive Service - Network Connection Issue: "
    "Could not connect to server on handle 564C05616740",
    "ERROR: Unable to reach the Microsoft OneDrive API service, unable to "
    "initialise application",
    # From the v2.5.12 source, printed in --monitor.
    "Microsoft OneDrive service is not reachable at this time. Will re-try on "
    "next sync attempt.",
    "Internet connectivity to Microsoft OneDrive service has been interrupted .. "
    "re-trying in the background",
]


@pytest.mark.parametrize("line", RCLONE_LINES)
def test_rclone_network_failures(line: str) -> None:
    assert rclone_offline(line)
    assert not rclone_auth_failure(line)  # not an expired sign-in


@pytest.mark.parametrize("line", ONEDRIVE_LINES)
def test_onedrive_network_failures(line: str) -> None:
    assert onedrive_offline(line)
    assert not onedrive_auth_failure(line)


@pytest.mark.parametrize(
    "line",
    [
        "Sync with Microsoft OneDrive is complete",
        "Successfully reached the Microsoft OneDrive Service",
        "INFO  : file.txt: Copied (new)",
    ],
)
def test_ordinary_lines_are_not_network_failures(line: str) -> None:
    assert not rclone_offline(line)
    assert not onedrive_offline(line)


def test_onedrive_says_when_it_is_back() -> None:
    assert is_network_restored(
        "Internet connectivity to Microsoft OneDrive service has been restored"
    )
    assert not is_network_restored(ONEDRIVE_LINES[2])


# --- Google Drive ---------------------------------------------------------------


def test_google_run_that_cannot_reach_drive(tmp_path: Path) -> None:
    harness = DriveHarness(tmp_path)
    account = signed_in_downloader(harness)
    harness.provider.sync_now(account)
    run = harness.runner.last
    run.emit(RCLONE_LINES[0], OutputStream.STDERR)
    run.finish(
        ProcessResult(
            exit_status=ExitStatus.NORMAL,
            exit_code=1,
            error_output=(RCLONE_LINES[0],),
        )
    )
    status = harness.provider.get_status(account)
    assert status.state is SyncState.ERROR
    assert status.offline
    assert status.error_message == GOOGLE_OFFLINE  # not Go's error text
    assert not status.sign_in_required


def test_google_refused_sign_in_wins_over_offline(tmp_path: Path) -> None:
    harness = DriveHarness(tmp_path)
    account = signed_in_downloader(harness)
    harness.provider.sync_now(account)
    run = harness.runner.last
    run.emit(RCLONE_LINES[1], OutputStream.STDERR)
    run.emit("ERROR : couldn't fetch token: invalid_grant", OutputStream.STDERR)
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    status = harness.provider.get_status(account)
    assert status.error_message == GOOGLE_SIGN_IN_EXPIRED
    assert status.sign_in_required and not status.offline


def test_google_stopped_run_is_not_offline(tmp_path: Path) -> None:
    harness = DriveHarness(tmp_path)
    account = signed_in_downloader(harness)
    harness.provider.sync_now(account)
    run = harness.runner.last
    run.emit(RCLONE_LINES[1], OutputStream.STDERR)
    harness.provider.stop_sync(account)
    run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert not harness.provider.get_status(account).offline


# --- OneDrive -------------------------------------------------------------------


def test_onedrive_single_run_that_cannot_reach_onedrive(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.sync_now(harness.account)
    run = harness.runner.last
    for line in ONEDRIVE_LINES[:2]:
        run.emit(line, OutputStream.STDOUT)
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.offline
    assert status.error_message == ONEDRIVE_MESSAGE

    # The mark belongs to that run only.
    harness.provider.sync_now(harness.account)
    harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.CRASHED))
    assert not harness.status().offline


def test_onedrive_monitor_stays_active_while_offline(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.start_sync(harness.account)
    run = harness.runner.last
    run.emit("Sync with Microsoft OneDrive is complete")
    assert harness.status().state is SyncState.IDLE

    run.emit(ONEDRIVE_LINES[2])
    status = harness.status()
    assert status.state is SyncState.IDLE and status.offline
    assert status.error_message is None

    run.emit("Internet connectivity to Microsoft OneDrive service has been restored")
    assert not harness.status().offline

    run.emit(ONEDRIVE_LINES[3])
    assert harness.status().offline
    run.emit("Starting a sync with Microsoft OneDrive")
    run.emit("Sync with Microsoft OneDrive is complete")
    assert not harness.status().offline  # a completed cycle reached it


def test_onedrive_monitor_stopped_while_offline(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.start_sync(harness.account)
    run = harness.runner.last
    run.emit(ONEDRIVE_LINES[2])
    harness.provider.stop_sync(harness.account)
    assert not harness.status().offline
    run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    status = harness.status()
    assert status.state is SyncState.STOPPED and not status.offline


# --- the scheduler --------------------------------------------------------------


@pytest.fixture
def world() -> World:
    world = World()
    world.account = make_account(interval=3600)
    world.saved[world.account.id] = world.account
    world.scheduler.enable(world.account)
    return world


def test_network_back_retries_an_offline_failure_soon(world: World) -> None:
    for _ in range(4):
        world.provider.finish(world.account, fail=True, offline=True)
        world.timers.run_all()
    world.provider.finish(world.account, fail=True, offline=True)
    assert world.delays() == [960]  # the fifth failure in a row

    world.scheduler.on_network_available()
    assert world.delays() == [5]
    world.timers.run_all()
    assert world.provider.get_status(world.account).is_active
    assert world.scheduler.failures(world.account.id) == 5  # kept


def test_network_back_leaves_other_failures_alone(world: World) -> None:
    world.provider.finish(world.account, fail=True)
    world.scheduler.on_network_available()
    assert world.delays() == [60]


def test_network_back_leaves_successful_and_running_accounts_alone(
    world: World,
) -> None:
    world.scheduler.on_network_available()  # running
    assert world.delays() == []
    world.provider.finish(world.account)
    world.scheduler.on_network_available()
    assert world.delays() == [3600]


# --- the network service ----------------------------------------------------------


def test_watcher_calls_back_only_when_online_again(qapp: object) -> None:
    calls: list[None] = []
    watcher = NetworkWatcher(lambda: calls.append(None))
    watcher.on_reachability(Reachability.Disconnected)  # whatever this computer is
    calls.clear()
    assert watcher.reachability is Reachability.Disconnected

    watcher.on_reachability(Reachability.Local)
    assert calls == []
    watcher.on_reachability(Reachability.Online)
    assert len(calls) == 1
    watcher.on_reachability(Reachability.Online)
    assert len(calls) == 1
