"""Interfaces that the outer layers must implement."""

from cloudsync_gui.domain.contracts.account_repository import AccountRepository
from cloudsync_gui.domain.contracts.cloud_provider import (
    CancelPreview,
    CloudProvider,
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
    "CancelPreview",
    "CloudProvider",
    "CredentialAccessDeniedError",
    "CredentialStore",
    "CredentialStoreError",
    "CredentialStoreUnavailableError",
    "ForcingProvider",
    "PreviewCallback",
    "PreviewingProvider",
    "ReconcilingProvider",
]
