"""Interfaces that the outer layers must implement."""

from cloudsync_gui.domain.contracts.account_repository import AccountRepository
from cloudsync_gui.domain.contracts.cloud_provider import (
    CloudProvider,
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
    "CloudProvider",
    "CredentialAccessDeniedError",
    "CredentialStore",
    "CredentialStoreError",
    "CredentialStoreUnavailableError",
    "ReconcilingProvider",
]
