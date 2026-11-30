"""OneDrive client notices about items it skipped (v2.5.12)."""

from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    unsupported_item_notice,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness


@pytest.mark.parametrize(
    "line",
    [
        "Skipping path - The Microsoft OneNote Notebook Package '/Notes' "
        "is not supported by this client",
        "Skipping path - The Microsoft OneNote Notebook File '/Notes/a.one' "
        "is not supported by this client",
        "The OneDrive item '/unsupported' is not supported by this client",
        "Skipping item - invalid name (Microsoft Naming Convention): bad?.txt",
    ],
)
def test_recognizes_client_messages(line: str) -> None:
    assert unsupported_item_notice(line) == line


@pytest.mark.parametrize(
    "line", ["Skipping file: excluded by user", "Uploading file: Notes.one"]
)
def test_ordinary_messages_are_not_unsupported_items(line: str) -> None:
    assert unsupported_item_notice(line) is None


@pytest.mark.parametrize("monitor", [True, False])
def test_warning_survives_a_successful_or_stopped_run(
    tmp_path: Path, monitor: bool
) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    if monitor:
        harness.provider.start_sync(harness.account)
    else:
        harness.provider.sync_now(harness.account)
    run = harness.runner.last
    assert "--verbose" in run.spec.arguments
    run.emit("Skipping item - invalid name (Microsoft Naming Convention): bad?.txt")
    warning = harness.provider.get_status(harness.account).warning_message
    assert warning is not None and "bad?.txt" in warning
    if monitor:
        harness.provider.stop_sync(harness.account)
        run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    else:
        run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))
    assert harness.provider.get_status(harness.account).warning_message == warning


def test_a_new_run_reports_new_findings(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(
        "Skipping item - invalid name (Microsoft Naming Convention): old?.txt"
    )
    harness.runner.last.finish(
        ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
    )
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(
        "Skipping item - invalid name (Microsoft Naming Convention): new?.txt"
    )
    warning = harness.provider.get_status(harness.account).warning_message or ""
    assert "new?.txt" in warning and "old?.txt" not in warning
