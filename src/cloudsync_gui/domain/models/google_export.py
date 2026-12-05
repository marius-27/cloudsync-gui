"""Preferences for exporting Google Drive's native documents.

Changing a format changes the filenames rclone sees. Callers must treat a
change as a synchronization policy change before running bisync again.
"""

from enum import StrEnum


class GoogleExportFormat(StrEnum):
    """Supported sets of export formats for native Google documents."""

    OFFICE = "office"
    OPEN_DOCUMENT = "open_document"
    LINKS = "links"

    @property
    def rclone_formats(self) -> str:
        """Ordered formats passed to rclone's ``--drive-export-formats``."""
        return {
            GoogleExportFormat.OFFICE: "docx,xlsx,pptx,svg",
            GoogleExportFormat.OPEN_DOCUMENT: "odt,ods,odp,svg",
            GoogleExportFormat.LINKS: "desktop",
        }[self]


DEFAULT_GOOGLE_EXPORT_FORMAT = GoogleExportFormat.OFFICE
"""Preserve rclone's existing default for newly configured accounts."""
