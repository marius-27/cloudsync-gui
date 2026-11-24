"""OneDrive support through the abraunegg OneDrive Client for Linux."""

from cloudsync_gui.infrastructure.providers.onedrive.detection import (
    ONEDRIVE_EXECUTABLE,
    ClientDetection,
    detect_onedrive_client,
    read_version_output,
)
from cloudsync_gui.infrastructure.providers.onedrive.versions import (
    MINIMUM_SUPPORTED_VERSION,
    format_version,
    is_supported,
    parse_version,
)

__all__ = [
    "MINIMUM_SUPPORTED_VERSION",
    "ONEDRIVE_EXECUTABLE",
    "ClientDetection",
    "detect_onedrive_client",
    "format_version",
    "is_supported",
    "parse_version",
    "read_version_output",
]
