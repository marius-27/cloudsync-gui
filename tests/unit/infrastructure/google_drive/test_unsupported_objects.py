"""rclone's notice about native documents it could not export."""

from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.processes import OutputStream
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    unexportable_document_type,
)
from tests.unit.infrastructure.google_drive.test_download import (
    OK,
    signed_in_downloader,
)
from tests.unit.infrastructure.google_drive.test_provider import Harness

NOTICE = (
    "NOTICE: Forms/survey: Skipping unexportable google document "
    '"application/vnd.google-apps.form". Use --drive-show-all-gdocs '
    "to include them in server side copy and move"
)


def test_parse_only_the_skipped_native_document_notice() -> None:
    assert unexportable_document_type(NOTICE) == "application/vnd.google-apps.form"
    assert unexportable_document_type('Ignoring unknown document type "x"') is None
    assert unexportable_document_type("Skipped a file") is None


@pytest.mark.parametrize("skipped", [True, False])
def test_a_successful_run_reports_a_skipped_document(
    tmp_path: Path, skipped: bool
) -> None:
    harness = Harness(tmp_path)
    account = signed_in_downloader(harness)
    harness.provider.sync_now(account)
    if skipped:
        harness.runner.last.emit(NOTICE, OutputStream.STDERR)
    harness.runner.last.finish(OK)
    warning = harness.provider.get_status(account).warning_message
    if skipped:
        assert warning is not None
        assert "application/vnd.google-apps.form" in warning
        assert "other items may also have been skipped" in warning
    else:
        assert warning is None
