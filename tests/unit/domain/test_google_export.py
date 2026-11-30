"""Google document export presets map to ordered rclone formats."""

import pytest

from cloudsync_gui.domain.models.google_export import GoogleExportFormat


@pytest.mark.parametrize(
    ("preset", "formats"),
    [
        (GoogleExportFormat.OFFICE, "docx,xlsx,pptx,svg"),
        (GoogleExportFormat.OPEN_DOCUMENT, "odt,ods,odp,svg"),
        (GoogleExportFormat.LINKS, "desktop"),
    ],
)
def test_rclone_export_formats(preset: GoogleExportFormat, formats: str) -> None:
    assert preset.rclone_formats == formats
