"""Previewing a OneDrive run with ``--sync --dry-run``."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import (
    PreviewAction,
    PreviewFailure,
    SyncPreview,
    SyncState,
)
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.onedrive.output import DryRunReader
from tests.unit.infrastructure.onedrive.test_provider import Harness

SUCCEEDED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in(first_two_way_done=False)
    return harness


def start(harness: Harness) -> tuple[list[SyncPreview | PreviewFailure], object]:
    results: list[SyncPreview | PreviewFailure] = []
    cancel = harness.provider.preview(harness.account, results.append)
    return results, cancel


def test_the_first_two_way_run_is_previewed_as_a_dry_run(harness: Harness) -> None:
    changes_before = len(harness.changes)
    results, _ = start(harness)
    arguments = list(harness.runner.last.spec.arguments)
    assert "--sync" in arguments and "--dry-run" in arguments
    assert "--monitor" not in arguments and "--resync" not in arguments

    run = harness.runner.last
    run.emit("DRY-RUN Configured. Output below shows what 'would' have occurred.")
    run.emit("Uploading new file: Documents/cv.pdf ... done")
    run.emit("Uploading modified file: notes.txt ... done")
    run.emit("Downloading file: Photos/beach.jpg ... done")
    run.emit("Deleting local file: old.txt")
    run.emit("Deleting item from Microsoft OneDrive: Trash/x.txt")
    run.finish(SUCCEEDED)

    (result,) = results
    assert isinstance(result, SyncPreview)
    assert result.examples[PreviewAction.UPLOAD] == ("Documents/cv.pdf", "notes.txt")
    assert result.examples[PreviewAction.DOWNLOAD] == ("Photos/beach.jpg",)
    assert result.count(PreviewAction.DELETE_LOCAL) == 1
    assert result.count(PreviewAction.DELETE_ONLINE) == 1
    # Nothing about the account changed: no status, still to be confirmed.
    assert len(harness.changes) == changes_before
    assert not harness.store.is_two_way_ready(
        harness.account.id, harness.account.sync_target.local_path
    )


def test_the_lock_is_held_during_the_preview(harness: Harness) -> None:
    start(harness)
    harness.provider.reconcile(harness.account)  # confirmed too early
    assert "another CloudSync GUI window" in (harness.status().error_message or "")
    harness.runner.runs[0].finish(SUCCEEDED)
    harness.provider.reconcile(harness.account)  # the lock was released
    assert harness.state() is SyncState.STARTING


def test_a_failed_dry_run_says_why(harness: Harness) -> None:
    results, _ = start(harness)
    harness.runner.last.finish(
        ProcessResult(
            exit_status=ExitStatus.NORMAL,
            exit_code=1,
            error_output=("ERROR: network unreachable",),
        )
    )
    assert results == [
        PreviewFailure("The dry run did not complete. ERROR: network unreachable")
    ]


def test_a_cancelled_dry_run_reports_nothing(harness: Harness) -> None:
    results, cancel = start(harness)
    assert callable(cancel)
    cancel()
    assert harness.runner.last.handle.stop_requests
    harness.runner.last.finish(
        ProcessResult(exit_status=ExitStatus.STOPPED, exit_code=0)
    )
    assert results == []


def test_problems_before_the_client_starts_are_reported_at_once(
    tmp_path: Path,
) -> None:
    harness = Harness(tmp_path)  # not signed in
    results, _ = start(harness)
    assert results == [
        PreviewFailure("This account is not signed in yet.", sign_in_required=True)
    ]
    assert harness.runner.runs == []


def test_only_action_lines_count() -> None:
    reader = DryRunReader()
    for line in (
        "Starting a sync with Microsoft OneDrive",
        "  Uploading new file: a b.txt ... done",
        "Uploading: progress 50%",
        "Deleting online folder from Microsoft OneDrive: Old",
        "Deleting local directory: Empty",
        "Downloading: 40%",
    ):
        reader.feed(line)
    result = reader.result()
    assert result.examples == {
        PreviewAction.UPLOAD: ("a b.txt",),
        PreviewAction.DELETE_ONLINE: ("Old",),
        PreviewAction.DELETE_LOCAL: ("Empty",),
    }
