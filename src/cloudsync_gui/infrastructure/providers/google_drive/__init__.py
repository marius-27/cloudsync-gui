"""Google Drive support through rclone."""

from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RCLONE_EXECUTABLE,
    RcloneDetection,
    detect_rclone,
)

__all__ = ["RCLONE_EXECUTABLE", "RcloneDetection", "detect_rclone"]
