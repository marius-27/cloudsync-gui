"""OneDrive support through the abraunegg OneDrive Client for Linux."""

from cloudsync_gui.infrastructure.processes.versions import (
    format_version,
    parse_version,
    read_version_output,
)
from cloudsync_gui.infrastructure.providers.onedrive.authorization import (
    REDIRECT_URI,
    OneDriveAuthorization,
    parse_response_url,
)
from cloudsync_gui.infrastructure.providers.onedrive.commands import (
    FORBIDDEN_OPTIONS,
    OneDriveCommandBuilder,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    ConfigWriteResult,
    OneDriveConfig,
    OneDriveConfigStore,
    default_config_root,
    parse_config,
)
from cloudsync_gui.infrastructure.providers.onedrive.detection import (
    ONEDRIVE_EXECUTABLE,
    ClientDetection,
    detect_onedrive_client,
)
from cloudsync_gui.infrastructure.providers.onedrive.disconnection import (
    MANAGE_ACCESS_URL,
    OneDriveAccountCleanup,
)
from cloudsync_gui.infrastructure.providers.onedrive.instances import (
    OneDriveInstance,
    running_instances,
    sync_dir_of,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    OneDriveEvent,
    classify_line,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    TOKEN_FILE_NAME,
    OneDriveProvider,
)
from cloudsync_gui.infrastructure.providers.onedrive.versions import (
    MINIMUM_SUPPORTED_VERSION,
    is_supported,
)
from cloudsync_gui.infrastructure.providers.onedrive.web import VERSION_HISTORY_URL

__all__ = [
    "FORBIDDEN_OPTIONS",
    "MANAGE_ACCESS_URL",
    "MINIMUM_SUPPORTED_VERSION",
    "ONEDRIVE_EXECUTABLE",
    "REDIRECT_URI",
    "TOKEN_FILE_NAME",
    "VERSION_HISTORY_URL",
    "ClientDetection",
    "ConfigWriteResult",
    "OneDriveAccountCleanup",
    "OneDriveAuthorization",
    "OneDriveCommandBuilder",
    "OneDriveConfig",
    "OneDriveConfigStore",
    "OneDriveEvent",
    "OneDriveInstance",
    "OneDriveProvider",
    "classify_line",
    "default_config_root",
    "detect_onedrive_client",
    "format_version",
    "is_supported",
    "parse_config",
    "parse_response_url",
    "parse_version",
    "read_version_output",
    "running_instances",
    "sync_dir_of",
]
