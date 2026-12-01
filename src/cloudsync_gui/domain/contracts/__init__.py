"""Interfaces that the outer layers must implement."""

from cloudsync_gui.domain.contracts.account_repository import AccountRepository
from cloudsync_gui.domain.contracts.cloud_provider import (
    BrowsingProvider,
    CancelCheck,
    CancelListing,
    CancelPreview,
    CloudProvider,
    CompatibilityCallback,
    CompatibilityCheckingProvider,
    FolderListCallback,
    ForcingProvider,
    PreviewCallback,
    PreviewingProvider,
    ReconcilingProvider,
    StorageCallback,
    StorageReportingProvider,
)
from cloudsync_gui.domain.contracts.conflicts import ConflictResolver, ConflictStore
from cloudsync_gui.domain.contracts.credential_store import (
    CredentialAccessDeniedError,
    CredentialStore,
    CredentialStoreError,
    CredentialStoreUnavailableError,
)

__all__ = [
    "AccountRepository",
    "BrowsingProvider",
    "CancelCheck",
    "CancelListing",
    "CancelPreview",
    "CloudProvider",
    "CompatibilityCallback",
    "CompatibilityCheckingProvider",
    "ConflictResolver",
    "ConflictStore",
    "CredentialAccessDeniedError",
    "CredentialStore",
    "CredentialStoreError",
    "CredentialStoreUnavailableError",
    "FolderListCallback",
    "ForcingProvider",
    "PreviewCallback",
    "PreviewingProvider",
    "ReconcilingProvider",
    "StorageCallback",
    "StorageReportingProvider",
]
