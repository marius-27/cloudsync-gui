"""Duplicate notices are surfaced without changing Drive objects."""

from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import duplicate_notice
from tests.unit.infrastructure.google_drive.test_download import (
    OK,
    signed_in_downloader,
)
from tests.unit.infrastructure.google_drive.test_provider import Harness
from tests.unit.infrastructure.google_drive.test_unsupported_objects import NOTICE


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "NOTICE: Work/report.txt: Duplicate object found in source - ignoring",
            "Work/report.txt",
        ),
        ("NOTICE: A: B: Duplicate directory found in destination - ignoring", "A: B"),
        ('NOTICE: listing: Duplicate line (keeping latest): "line"', ""),
        ("NOTICE: New or changed in both paths - duplicate.txt", None),
    ],
)
def test_recognizes_reported_duplicates(line: str, expected: str | None) -> None:
    assert duplicate_notice(line) == expected


@pytest.mark.parametrize("succeeded", [True, False])
def test_duplicate_is_reported_to_user(tmp_path: Path, succeeded: bool) -> None:
    harness = Harness(tmp_path)
    account = signed_in_downloader(harness)
    harness.provider.sync_now(account)
    run = harness.runner.last
    run.emit(NOTICE, OutputStream.STDERR)
    run.emit(
        "NOTICE: Work/report.txt: Duplicate object found in source - ignoring",
        OutputStream.STDERR,
    )
    run.finish(OK if succeeded else ProcessResult(exit_status=ExitStatus.CRASHED))
    status = harness.provider.get_status(account)
    message = status.warning_message if succeeded else status.error_message
    assert message is not None
    assert "Work/report.txt" in message and "Google Drive" in message
    if succeeded:
        assert "application/vnd.google-apps.form" in message
    assert "dedupe" not in run.spec.arguments


def test_duplicate_remains_visible_if_run_is_stopped(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    account = signed_in_downloader(harness)
    harness.provider.sync_now(account)
    harness.runner.last.emit(
        "NOTICE: Work: Duplicate directory found in source - ignoring",
        OutputStream.STDERR,
    )
    harness.provider.stop_sync(account)
    harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert "duplicate" in (harness.provider.get_status(account).warning_message or "")
