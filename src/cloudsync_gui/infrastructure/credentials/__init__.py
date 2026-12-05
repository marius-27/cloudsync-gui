"""Keeping secrets in the system's secret storage."""

from cloudsync_gui.infrastructure.credentials.keyring_store import (
    SERVICE_NAME,
    KeyringCredentialStore,
    secret_service_backend,
)

__all__ = ["SERVICE_NAME", "KeyringCredentialStore", "secret_service_backend"]
