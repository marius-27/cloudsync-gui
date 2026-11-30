"""Provider limitations reach the user through the actual adapters."""

from pathlib import Path

from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.presentation.labels import status_message
from tests.unit.infrastructure.google_drive.test_download import (
    OK,
    signed_in_downloader,
)
from tests.unit.infrastructure.google_drive.test_provider import (
    Harness as GoogleHarness,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness as OneDriveHarness


def test_google_duplicate_and_unexportable_document_are_both_visible(
    tmp_path: Path,
) -> None:
    app = GoogleHarness(tmp_path)
    account = signed_in_downloader(app)
    app.provider.sync_now(account)
    run = app.runner.last
    run.emit(
        "NOTICE: Forms/survey: Skipping unexportable google document "
        '"application/vnd.google-apps.form". Use --drive-show-all-gdocs '
        "to include them in server side copy and move",
        OutputStream.STDERR,
    )
    run.emit(
        "NOTICE: Work/report.txt: Duplicate object found in source - ignoring",
        OutputStream.STDERR,
    )
    run.finish(OK)
    message = status_message(account.display_name, app.provider.get_status(account))
    assert "application/vnd.google-apps.form" in message
    assert "Work/report.txt" in message
    assert "not have synchronized" in message
    assert "dedupe" not in run.spec.arguments


def test_onedrive_monitor_reports_unsupported_items_after_it_stops(
    tmp_path: Path,
) -> None:
    app = OneDriveHarness(tmp_path)
    app.sign_in()
    app.provider.start_sync(app.account)
    run = app.runner.last
    assert "--verbose" in run.spec.arguments
    run.emit(
        "Skipping path - The Microsoft OneNote Notebook Package '/Notes' "
        "is not supported by this client"
    )
    app.provider.stop_sync(app.account)
    run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    message = status_message(
        app.account.display_name, app.provider.get_status(app.account)
    )
    assert "OneNote" in message
    assert "may also have been skipped" in message
