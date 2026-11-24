"""Google Drive support through rclone."""

from cloudsync_gui.infrastructure.providers.google_drive.capabilities import (
    MINIMUM_SUPPORTED_VERSION,
    REQUIRED_BISYNC_OPTIONS,
    RcloneCapabilities,
    probe_capabilities,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RCLONE_EXECUTABLE,
    RcloneDetection,
    detect_rclone,
)

__all__ = [
    "MINIMUM_SUPPORTED_VERSION",
    "RCLONE_EXECUTABLE",
    "REQUIRED_BISYNC_OPTIONS",
    "RcloneCapabilities",
    "RcloneDetection",
    "detect_rclone",
    "probe_capabilities",
]
