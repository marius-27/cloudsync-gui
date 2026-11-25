"""Core domain models."""

from cloudsync_gui.domain.models.account import AccountId, CloudAccount
from cloudsync_gui.domain.models.engine import EngineInfo
from cloudsync_gui.domain.models.oauth_client import (
    GOOGLE_CLIENT_ID_SUFFIX,
    OAuthClient,
)
from cloudsync_gui.domain.models.profile import AccountProfile, new_account_id
from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.domain.models.storage import StorageUsage
from cloudsync_gui.domain.models.sync_status import SyncState, SyncStatus
from cloudsync_gui.domain.models.sync_target import (
    SyncDirection,
    SyncTarget,
    paths_overlap,
)

__all__ = [
    "GOOGLE_CLIENT_ID_SUFFIX",
    "AccountId",
    "AccountProfile",
    "CloudAccount",
    "EngineInfo",
    "OAuthClient",
    "ProviderType",
    "StorageUsage",
    "SyncDirection",
    "SyncState",
    "SyncStatus",
    "SyncTarget",
    "new_account_id",
    "paths_overlap",
]
