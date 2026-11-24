"""Google Drive support through rclone."""

from cloudsync_gui.infrastructure.providers.google_drive.capabilities import (
    MINIMUM_SUPPORTED_VERSION,
    REQUIRED_BISYNC_OPTIONS,
    RcloneCapabilities,
    probe_capabilities,
)
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    FORBIDDEN_OPTIONS,
    FORBIDDEN_SUBCOMMANDS,
    GoogleDriveCommandBuilder,
    remote_spec,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    REMOTE_NAME,
    DriveScope,
    DriveSettings,
    RcloneConfigStore,
    default_config_root,
    default_state_root,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RCLONE_EXECUTABLE,
    RcloneDetection,
    detect_rclone,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    SYNC_NOT_AVAILABLE,
    GoogleDriveProvider,
    settings_for,
)
from cloudsync_gui.infrastructure.providers.google_drive.storage import (
    StorageResult,
    parse_about_json,
)

__all__ = [
    "FORBIDDEN_OPTIONS",
    "FORBIDDEN_SUBCOMMANDS",
    "MINIMUM_SUPPORTED_VERSION",
    "RCLONE_EXECUTABLE",
    "REMOTE_NAME",
    "REQUIRED_BISYNC_OPTIONS",
    "SYNC_NOT_AVAILABLE",
    "DriveScope",
    "DriveSettings",
    "GoogleDriveCommandBuilder",
    "GoogleDriveProvider",
    "RcloneCapabilities",
    "RcloneConfigStore",
    "RcloneDetection",
    "StorageResult",
    "default_config_root",
    "default_state_root",
    "detect_rclone",
    "parse_about_json",
    "probe_capabilities",
    "remote_spec",
    "settings_for",
]
