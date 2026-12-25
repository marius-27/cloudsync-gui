"""Google Drive support through rclone."""

from cloudsync_gui.domain.models import StorageResult
from cloudsync_gui.infrastructure.providers.google_drive.authorization import (
    GoogleDriveAuthorization,
    parse_token,
)
from cloudsync_gui.infrastructure.providers.google_drive.backups import (
    default_backup_root,
    new_backup_dir,
    restore_interrupted,
)
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    ACCESS_CHECK_FILE,
    DEFAULT_MAX_DELETE_PERCENT,
    RECONCILED_MARKER,
    RESYNC_MODE,
    BisyncPolicy,
    ConflictResolution,
    is_reconciled,
    mark_reconciled,
    paths_fit_state_names,
    sign_in_fingerprint,
)
from cloudsync_gui.infrastructure.providers.google_drive.capabilities import (
    MINIMUM_SUPPORTED_VERSION,
    REQUIRED_BISYNC_OPTIONS,
    RcloneCapabilities,
    probe_capabilities,
)
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    CONFIG_PASSWORD_VARIABLE,
    FORBIDDEN_OPTIONS,
    FORBIDDEN_SUBCOMMANDS,
    ISOLATED_ENVIRONMENT_PREFIXES,
    GoogleDriveCommandBuilder,
    authorization_blob,
    remote_spec,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    REMOTE_NAME,
    DriveScope,
    DriveSettings,
    RcloneAccountFiles,
    RcloneConfigAccessError,
    RcloneConfigStore,
    default_cache_root,
    default_config_root,
    default_state_root,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RCLONE_EXECUTABLE,
    RcloneDetection,
    detect_rclone,
)
from cloudsync_gui.infrastructure.providers.google_drive.disconnection import (
    REVOKE_URL,
    GoogleAccessRevoker,
    GoogleDriveAccountCleanup,
)
from cloudsync_gui.infrastructure.providers.google_drive.instances import (
    transfers_using,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    MASS_DELETION,
    NOT_TWO_WAY,
    RECONCILIATION_REQUIRED,
    STOP_GRACE_PERIOD,
    TWO_WAY_STOP_GRACE_PERIOD,
    GoogleDriveProvider,
    settings_for,
)
from cloudsync_gui.infrastructure.providers.google_drive.storage import (
    parse_about_json,
)
from cloudsync_gui.infrastructure.providers.google_drive.web import (
    VERSION_HISTORY_URL,
)

__all__ = [
    "ACCESS_CHECK_FILE",
    "CONFIG_PASSWORD_VARIABLE",
    "DEFAULT_MAX_DELETE_PERCENT",
    "FORBIDDEN_OPTIONS",
    "FORBIDDEN_SUBCOMMANDS",
    "ISOLATED_ENVIRONMENT_PREFIXES",
    "MASS_DELETION",
    "MINIMUM_SUPPORTED_VERSION",
    "NOT_TWO_WAY",
    "RCLONE_EXECUTABLE",
    "RECONCILED_MARKER",
    "RECONCILIATION_REQUIRED",
    "REMOTE_NAME",
    "REQUIRED_BISYNC_OPTIONS",
    "RESYNC_MODE",
    "REVOKE_URL",
    "STOP_GRACE_PERIOD",
    "TWO_WAY_STOP_GRACE_PERIOD",
    "VERSION_HISTORY_URL",
    "BisyncPolicy",
    "ConflictResolution",
    "DriveScope",
    "DriveSettings",
    "GoogleAccessRevoker",
    "GoogleDriveAccountCleanup",
    "GoogleDriveAuthorization",
    "GoogleDriveCommandBuilder",
    "GoogleDriveProvider",
    "RcloneAccountFiles",
    "RcloneCapabilities",
    "RcloneConfigAccessError",
    "RcloneConfigStore",
    "RcloneDetection",
    "StorageResult",
    "authorization_blob",
    "default_backup_root",
    "default_cache_root",
    "default_config_root",
    "default_state_root",
    "detect_rclone",
    "is_reconciled",
    "mark_reconciled",
    "new_backup_dir",
    "parse_about_json",
    "parse_token",
    "paths_fit_state_names",
    "probe_capabilities",
    "remote_spec",
    "restore_interrupted",
    "settings_for",
    "sign_in_fingerprint",
    "transfers_using",
]
