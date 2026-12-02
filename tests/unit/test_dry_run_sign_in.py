"""A dry run tells an expired sign-in (or no network) apart from a failure."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import CloudAccount, PreviewFailure, SyncPreview
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    OFFLINE as GOOGLE_OFFLINE,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    SIGN_IN_EXPIRED as GOOGLE_SIGN_IN_EXPIRED,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    OFFLINE as ONEDRIVE_OFFLINE,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    SIGN_IN_EXPIRED as ONEDRIVE_SIGN_IN_EXPIRED,
)
from tests.unit.infrastructure.google_drive.test_download import (
    signed_in_downloader,
)
from tests.unit.infrastructure.google_drive.test_provider import (
    Harness as DriveHarness,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness

FAILED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1)
REAUTH = (
    "ERROR: You will need to issue a --reauth and re-authorise this client to "
    "obtain a fresh auth token."
)
UNREACHABLE = (
    "ERROR: Unable to reach the Microsoft OneDrive API service, unable to "
    "initialise application"
)


def onedrive_preview(tmp_path: Path, *lines: str) -> PreviewFailure | SyncPreview:
    harness = Harness(tmp_path)
    harness.sign_in(first_two_way_done=False)
    results: list[SyncPreview | PreviewFailure] = []
    harness.provider.preview(harness.account, results.append)
    run = harness.runner.last
    for line in lines:
        run.emit(line, OutputStream.STDOUT)
    for number in range(30):  # pushes the line out of the result's tail
        run.emit(f"Processing item {number}")
    run.finish(FAILED)
    (result,) = results
    return result


def test_onedrive_dry_run_with_an_expired_sign_in(tmp_path: Path) -> None:
    assert onedrive_preview(tmp_path, REAUTH) == PreviewFailure(
        ONEDRIVE_SIGN_IN_EXPIRED, sign_in_required=True
    )


def test_onedrive_dry_run_without_network(tmp_path: Path) -> None:
    assert onedrive_preview(tmp_path, UNREACHABLE) == PreviewFailure(
        ONEDRIVE_OFFLINE, offline=True
    )


def test_onedrive_dry_run_failing_otherwise(tmp_path: Path) -> None:
    result = onedrive_preview(tmp_path, "ERROR: disk full")
    assert isinstance(result, PreviewFailure)
    assert not result.sign_in_required and not result.offline
    assert result.message.startswith("The dry run did not complete.")


def test_onedrive_dry_run_of_an_account_never_signed_in(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    results: list[SyncPreview | PreviewFailure] = []
    harness.provider.preview(harness.account, results.append)
    (result,) = results
    assert isinstance(result, PreviewFailure) and result.sign_in_required


@pytest.fixture
def drive(tmp_path: Path) -> tuple[DriveHarness, CloudAccount]:
    harness = DriveHarness(tmp_path)
    return harness, signed_in_downloader(harness)


def google_preview(
    drive: tuple[DriveHarness, CloudAccount], line: str
) -> PreviewFailure | SyncPreview:
    harness, account = drive
    results: list[SyncPreview | PreviewFailure] = []
    harness.provider.preview(account, results.append)
    harness.runner.last.emit(line, OutputStream.STDERR)
    harness.runner.last.finish(FAILED)
    (result,) = results
    return result


def test_google_dry_run_with_an_expired_sign_in(
    drive: tuple[DriveHarness, CloudAccount],
) -> None:
    line = "CRITICAL: couldn't fetch token: invalid_grant"
    assert google_preview(drive, line) == PreviewFailure(
        GOOGLE_SIGN_IN_EXPIRED, sign_in_required=True
    )


def test_google_dry_run_without_network(
    drive: tuple[DriveHarness, CloudAccount],
) -> None:
    line = "Failed to sync: dial tcp: lookup www.googleapis.com: no such host"
    assert google_preview(drive, line) == PreviewFailure(GOOGLE_OFFLINE, offline=True)
