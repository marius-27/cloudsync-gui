"""OneDrive support through the abraunegg OneDrive Client for Linux."""

from cloudsync_gui.infrastructure.providers.onedrive.detection import (
    ONEDRIVE_EXECUTABLE,
    ClientDetection,
    detect_onedrive_client,
    read_version_output,
)

__all__ = [
    "ONEDRIVE_EXECUTABLE",
    "ClientDetection",
    "detect_onedrive_client",
    "read_version_output",
]
