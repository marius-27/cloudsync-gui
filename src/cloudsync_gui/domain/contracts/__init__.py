"""Interfaces that the outer layers must implement."""

from cloudsync_gui.domain.contracts.account_repository import AccountRepository
from cloudsync_gui.domain.contracts.cloud_provider import (
    BrowsingProvider,
    CancelListing,
    CancelPreview,
    CloudProvider,
    FolderListCallback,
    ForcingProvider,
    PreviewCallback,
    PreviewingProvider,
    ReconcilingProvider,
)
from cloudsync_gui.domain.contracts.credential_store import (
    CredentialAccessDeniedError,
    CredentialStore,
    CredentialStoreError,
    CredentialStoreUnavailableError,
)

__all__ = [
    "AccountRepository",
    "BrowsingProvider",
    "CancelListing",
    "CancelPreview",
    "CloudProvider",
    "CredentialAccessDeniedError",
    "CredentialStore",
    "CredentialStoreError",
    "CredentialStoreUnavailableError",
    "FolderListCallback",
    "ForcingProvider",
    "PreviewCallback",
    "PreviewingProvider",
    "ReconcilingProvider",
]
