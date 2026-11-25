"""Where the application keeps secrets (Repository Pattern for credentials)."""

from abc import ABC, abstractmethod

from cloudsync_gui.domain.models import (
    AccountId,
    CredentialKey,
    CredentialKind,
    Secret,
)


class CredentialStoreError(Exception):
    """The secret storage could not carry out the request."""


class CredentialStoreUnavailableError(CredentialStoreError):
    """There is no usable secret storage, e.g. no Secret Service running.

    Callers decide what to do then: keep the secret out of persistent
    storage, or explain to the user why it cannot be remembered.
    """


class CredentialAccessDeniedError(CredentialStoreError):
    """The storage is locked and the user declined to unlock it."""


class CredentialStore(ABC):
    """Stores secrets by account and kind.

    The rest of the application depends only on this interface: the system
    keyring, an in-memory store for tests or a future alternative can be
    swapped without changing the code that needs a secret.

    Every method may raise :class:`CredentialStoreUnavailableError` or
    :class:`CredentialAccessDeniedError`.
    """

    @property
    @abstractmethod
    def description(self) -> str:
        """Where secrets end up, in words for the user (e.g. "KDE Wallet")."""

    @abstractmethod
    def get(self, key: CredentialKey) -> Secret | None:
        """The stored secret, or None if there is none."""

    @abstractmethod
    def set(self, key: CredentialKey, secret: Secret) -> None:
        """Store ``secret``, replacing any previous one for ``key``."""

    @abstractmethod
    def delete(self, key: CredentialKey) -> None:
        """Forget the secret. Does nothing if there is none."""

    def delete_account(self, account_id: AccountId) -> None:
        """Forget every secret of the account, e.g. when it is removed."""
        for kind in CredentialKind:
            self.delete(CredentialKey(account_id, kind))
