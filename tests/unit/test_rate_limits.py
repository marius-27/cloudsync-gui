"""A service that refuses requests for a while slows the account down (D36)."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import AccountId, CloudAccount, SyncState, SyncStatus
from cloudsync_gui.domain.models.scheduling import needs_the_user
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    DriveScope,
    DriveSettings,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    is_authentication_failure,
    is_network_failure,
    is_rate_limited,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    OFFLINE,
    RATE_LIMITED,
    SHARED_CLIENT_HINT,
    SLOWED_DOWN,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import is_throttled
from tests.unit.application.test_periodic_scheduler import World, make_account
from tests.unit.infrastructure.google_drive.test_download import (
    signed_in_downloader,
)
from tests.unit.infrastructure.google_drive.test_provider import (
    Harness as DriveHarness,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness

ACCOUNT = AccountId("a")

# --- the domain ---------------------------------------------------------------


def test_only_engine_reported_states_are_rate_limited() -> None:
    for state in (SyncState.STOPPED, SyncState.STOPPING):
        with pytest.raises(DomainValidationError):
            SyncStatus(account_id=ACCOUNT, state=state, rate_limited=True)
    failed = SyncStatus(account_id=ACCOUNT, state=SyncState.STARTING).fail(
        "limited", rate_limited=True
    )
    assert failed.rate_limited and not needs_the_user(failed)
    assert not failed.transition_to(SyncState.STOPPED).rate_limited
    slowed = SyncStatus(account_id=ACCOUNT, state=SyncState.SYNCING, rate_limited=True)
    assert not slowed.finish_sync(datetime(2026, 12, 2, tzinfo=UTC)).rate_limited


# --- the engines' messages ------------------------------------------------------

RCLONE_LINES = [
    # Google's answers as rclone's drive backend prints them (not seen live).
    "ERROR : notes.txt: Failed to copy: googleapi: Error 403: User rate limit "
    "exceeded., userRateLimitExceeded",
    "ERROR : : error reading source root directory: googleapi: Error 403: Rate "
    "Limit Exceeded, rateLimitExceeded",
    "ERROR : Attempt 1/3 failed with 1 errors and: googleapi: Error 429: Too Many "
    "Requests",
    "googleapi: Error 403: Quota exceeded for quota metric 'Queries' and limit "
    "'Queries per minute per user'",
]

ONEDRIVE_LINES = [
    # From the onedrive v2.5.12 source (onedrive.d), printed with --verbose.
    "Handling a Microsoft Graph API HTTP 429 Response Code (Too Many Requests) - "
    "Internal Thread ID: ICO4ELBlGXFwyTzh",
    "HTTP request returned status code 503 (Service Unavailable) when attempting "
    "to query the Microsoft Graph API Service - retrying applicable request in "
    "30 seconds - Internal Thread ID: ICO4ELBlGXFwyTzh",
]


@pytest.mark.parametrize("line", RCLONE_LINES)
def test_rclone_rate_limits(line: str) -> None:
    assert is_rate_limited(line)
    assert not is_authentication_failure(line)
    assert not is_network_failure(line)


@pytest.mark.parametrize("line", ONEDRIVE_LINES)
def test_onedrive_throttling(line: str) -> None:
    assert is_throttled(line)


@pytest.mark.parametrize(
    "line",
    [
        "INFO  : notes.txt: Copied (new)",
        "Sync with Microsoft OneDrive is complete",
        "Retrying the respective Microsoft Graph API call for Internal Thread ID: x",
    ],
)
def test_ordinary_lines_are_not_rate_limits(line: str) -> None:
    assert not is_rate_limited(line)
    assert not is_throttled(line)


# --- Google Drive ---------------------------------------------------------------


def failed_run(harness: DriveHarness, account: CloudAccount, *lines: str) -> None:
    harness.provider.sync_now(account)
    run = harness.runner.last
    for line in lines:
        run.emit(line, OutputStream.STDERR)
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))


def test_google_run_refused_with_the_shared_client(tmp_path: Path) -> None:
    harness = DriveHarness(tmp_path)
    account = signed_in_downloader(harness)
    failed_run(harness, account, RCLONE_LINES[0])
    status = harness.provider.get_status(account)
    assert status.state is SyncState.ERROR
    assert status.rate_limited and not status.offline
    assert status.error_message == RATE_LIMITED + SHARED_CLIENT_HINT


def test_google_run_refused_with_an_own_client(tmp_path: Path) -> None:
    harness = DriveHarness(tmp_path)
    account = signed_in_downloader(harness)
    path = harness.store.write(
        account.id,
        DriveSettings(
            scope=DriveScope.READ_ONLY,
            client_id="123-abc.apps.googleusercontent.com",
            client_secret="secret",
        ),
    )
    token = json.dumps({"access_token": "x", "refresh_token": "r"})
    path.write_text(path.read_text().rstrip() + f"\ntoken = {token}\n")
    failed_run(harness, account, RCLONE_LINES[2])
    assert harness.provider.get_status(account).error_message == RATE_LIMITED


def test_google_offline_wins_over_rate_limit(tmp_path: Path) -> None:
    harness = DriveHarness(tmp_path)
    account = signed_in_downloader(harness)
    failed_run(
        harness,
        account,
        RCLONE_LINES[1],
        "Failed to sync: dial tcp: lookup www.googleapis.com: no such host",
    )
    status = harness.provider.get_status(account)
    assert status.offline and not status.rate_limited
    assert status.error_message == OFFLINE


def test_google_run_slowed_down_but_finished(tmp_path: Path) -> None:
    harness = DriveHarness(tmp_path)
    account = signed_in_downloader(harness)
    harness.provider.sync_now(account)
    run = harness.runner.last
    run.emit(RCLONE_LINES[2], OutputStream.STDERR)  # the next attempt worked
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))
    status = harness.provider.get_status(account)
    assert status.state is SyncState.STOPPED
    assert status.warning_message == SLOWED_DOWN


# --- OneDrive -------------------------------------------------------------------


def test_onedrive_monitor_is_slowed_down_until_the_cycle_ends(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.start_sync(harness.account)
    run = harness.runner.last
    run.emit("Starting a sync with Microsoft OneDrive")
    run.emit(ONEDRIVE_LINES[0])
    status = harness.status()
    assert status.state is SyncState.SYNCING and status.rate_limited
    assert status.error_message is None

    run.emit("Sync with Microsoft OneDrive is complete")
    status = harness.status()
    assert status.state is SyncState.IDLE and not status.rate_limited


# --- the scheduler --------------------------------------------------------------


def test_a_rate_limited_failure_waits_at_least_fifteen_minutes() -> None:
    world = World()  # every 10 minutes
    world.account = make_account(interval=600)
    world.saved[world.account.id] = world.account
    world.scheduler.enable(world.account)
    delays = []
    for _ in range(6):
        world.provider.finish(world.account, fail=True, rate_limited=True)
        [delay] = world.delays()
        delays.append(delay)
        world.timers.run_all()
    # Longer than the interval, unlike other failures (60, 120, …, 600).
    assert delays == [900, 900, 900, 900, 900, 900]

    world.provider.finish(world.account, fail=True)
    assert world.delays() == [600]  # an ordinary failure again
