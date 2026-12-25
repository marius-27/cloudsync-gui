"""Core domain models."""

from cloudsync_gui.domain.models.account import (
    AccountId,
    CloudAccount,
    is_safe_account_id,
)
from cloudsync_gui.domain.models.browsing import (
    FolderListing,
    FolderListingFailure,
    merge_listings,
)
from cloudsync_gui.domain.models.capabilities import (
    ProviderCapabilities,
    provider_capabilities,
)
from cloudsync_gui.domain.models.compatibility import (
    CompatibilityFailure,
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
)
from cloudsync_gui.domain.models.conflict import ConflictChoice, SyncConflict
from cloudsync_gui.domain.models.conflict_policy import (
    DEFAULT_CONFLICT_POLICY,
    ConflictPolicy,
    supports_conflict_policy,
)
from cloudsync_gui.domain.models.credentials import (
    CredentialKey,
    CredentialKind,
    Secret,
)
from cloudsync_gui.domain.models.direction_change import (
    DirectionChangeRisk,
    RiskLevel,
    direction_change_risks,
    needs_confirmation,
)
from cloudsync_gui.domain.models.engine import EngineInfo
from cloudsync_gui.domain.models.file_content import ContentKind, FileContent
from cloudsync_gui.domain.models.folders import (
    REMOVABLE_MEDIA_FOLDERS,
    SYSTEM_FOLDERS,
    TEMPORARY_FOLDERS,
    FolderChecker,
    FolderIssue,
    FolderProblem,
    FolderRules,
)
from cloudsync_gui.domain.models.google_export import (
    DEFAULT_GOOGLE_EXPORT_FORMAT,
    GoogleExportFormat,
)
from cloudsync_gui.domain.models.kept_backup import KeptBackup
from cloudsync_gui.domain.models.oauth_client import (
    GOOGLE_CLIENT_ID_SUFFIX,
    OAuthClient,
)
from cloudsync_gui.domain.models.preview import (
    PreviewAction,
    PreviewFailure,
    PreviewTally,
    SyncPreview,
)
from cloudsync_gui.domain.models.profile import AccountProfile, new_account_id
from cloudsync_gui.domain.models.provider import (
    DEFAULT_SYNC_INTERVAL,
    MAXIMUM_SYNC_INTERVAL,
    ProviderType,
    default_deletion_limit,
    deletion_limit_range,
    minimum_sync_interval,
)
from cloudsync_gui.domain.models.scheduling import (
    DEFAULT_CHANGE_DELAY,
    DEFAULT_RUN_ECHO,
    MAX_PARALLEL_RUNS,
    RetryPolicy,
    SchedulePolicy,
    has_continuous_mode,
    needs_the_user,
)
from cloudsync_gui.domain.models.selection import (
    FolderState,
    SelectionMode,
    SelectiveSync,
    folder_path,
    needs_full_comparison,
    selection_problem,
    supports_selection,
)
from cloudsync_gui.domain.models.settings import (
    ApplicationSettings,
    Language,
    NotificationPreferences,
    Theme,
)
from cloudsync_gui.domain.models.storage import (
    AccountStorage,
    LocalUsage,
    StorageResult,
    StorageUsage,
)
from cloudsync_gui.domain.models.sync_status import SyncState, SyncStatus
from cloudsync_gui.domain.models.sync_target import (
    SyncDirection,
    SyncTarget,
    paths_overlap,
)
from cloudsync_gui.domain.models.transfers import TransferProgress, TransferSummary

__all__ = [
    "DEFAULT_CHANGE_DELAY",
    "DEFAULT_CONFLICT_POLICY",
    "DEFAULT_GOOGLE_EXPORT_FORMAT",
    "DEFAULT_RUN_ECHO",
    "DEFAULT_SYNC_INTERVAL",
    "GOOGLE_CLIENT_ID_SUFFIX",
    "MAXIMUM_SYNC_INTERVAL",
    "MAX_PARALLEL_RUNS",
    "REMOVABLE_MEDIA_FOLDERS",
    "SYSTEM_FOLDERS",
    "TEMPORARY_FOLDERS",
    "AccountId",
    "AccountProfile",
    "AccountStorage",
    "ApplicationSettings",
    "CloudAccount",
    "CompatibilityFailure",
    "CompatibilityIssue",
    "CompatibilityProblem",
    "CompatibilityReport",
    "ConflictChoice",
    "ConflictPolicy",
    "ContentKind",
    "CredentialKey",
    "CredentialKind",
    "DirectionChangeRisk",
    "EngineInfo",
    "FileContent",
    "FolderChecker",
    "FolderIssue",
    "FolderListing",
    "FolderListingFailure",
    "FolderProblem",
    "FolderRules",
    "FolderState",
    "GoogleExportFormat",
    "KeptBackup",
    "Language",
    "LocalUsage",
    "NotificationPreferences",
    "OAuthClient",
    "PreviewAction",
    "PreviewFailure",
    "PreviewTally",
    "ProviderCapabilities",
    "ProviderType",
    "RetryPolicy",
    "RiskLevel",
    "SchedulePolicy",
    "Secret",
    "SelectionMode",
    "SelectiveSync",
    "StorageResult",
    "StorageUsage",
    "SyncConflict",
    "SyncDirection",
    "SyncPreview",
    "SyncState",
    "SyncStatus",
    "SyncTarget",
    "Theme",
    "TransferProgress",
    "TransferSummary",
    "default_deletion_limit",
    "deletion_limit_range",
    "direction_change_risks",
    "folder_path",
    "has_continuous_mode",
    "is_safe_account_id",
    "merge_listings",
    "minimum_sync_interval",
    "needs_confirmation",
    "needs_full_comparison",
    "needs_the_user",
    "new_account_id",
    "paths_overlap",
    "provider_capabilities",
    "selection_problem",
    "supports_conflict_policy",
    "supports_selection",
]
