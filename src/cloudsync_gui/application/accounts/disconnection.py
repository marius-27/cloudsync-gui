"""Disconnecting an account without losing any of the user's files (FR-01).

Disconnecting removes what this application keeps for the account: its
sign-in token, the engine's configuration, cache and sync state, and the
profile. It never deletes the local folder or anything online: the files
stay where they are, on this computer and in the cloud.
"""

import logging
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from cloudsync_gui.application.errors import ApplicationError
from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import (
    AccountRepository,
    CredentialStore,
    CredentialStoreError,
    CredentialStoreUnavailableError,
)
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncStatus,
)

_log = logging.getLogger(__name__)


class AccountStillSyncingError(ApplicationError):
    """The account is synchronizing; it must be stopped first."""


class AccountDataRemovalError(ApplicationError):
    """The account's data could not be removed. The profile was kept."""


@dataclass(frozen=True, slots=True)
class RevocationResult:
    """How an attempt to revoke the application's access ended."""

    revoked: bool
    message: str


type StatusReader = Callable[[CloudAccount], SyncStatus]
type RevocationCallback = Callable[[RevocationResult], None]


class AccountDataCleanup(ABC):
    """Removes one provider's engine data for an account."""

    @abstractmethod
    def remove_account_data(self, account: CloudAccount) -> None:
        """Delete the account's token, engine configuration, cache and state.

        Must never touch the local sync folder or online data, and must be
        safe to call again after a partial failure.

        Raises:
            OSError: Something could not be deleted.
        """


class AccessRevoker(ABC):
    """Asks a service to cancel the access it granted to this application."""

    @abstractmethod
    def revoke(self, account: CloudAccount, on_finished: RevocationCallback) -> None:
        """Start revoking without blocking.

        Whatever is needed (the token) is read before this returns, so the
        local data may be deleted right afterwards. ``on_finished`` is called
        exactly once, later.
        """


def _ignore(_: RevocationResult) -> None:
    pass


@dataclass(frozen=True, slots=True, kw_only=True)
class AccountDisconnection:
    """The "remove account" use case."""

    repository: AccountRepository
    status_of: StatusReader
    cleanups: Mapping[ProviderType, AccountDataCleanup]
    revokers: Mapping[ProviderType, AccessRevoker] = field(
        default_factory=lambda: MappingProxyType({})
    )
    credentials: CredentialStore | None = None
    """Where the account's secrets are kept; they are deleted with it."""
    back_up: BackUp = no_backup
    """Called before anything is removed; if it fails, nothing is."""

    def can_revoke(self, provider: ProviderType) -> bool:
        """Whether the service lets this application cancel its own access."""
        return provider in self.revokers

    def disconnect(
        self,
        profile: AccountProfile,
        *,
        revoke_access: bool = False,
        on_revoked: RevocationCallback = _ignore,
    ) -> None:
        """Remove the account's data and then its profile.

        The data goes first: if that fails, the profile stays, so the user
        still sees the account and can try again. Removing the profile last
        also means no token is ever left behind for an account the
        application no longer lists.

        Raises:
            AccountStillSyncingError: The account is synchronizing.
            AccountDataRemovalError: Its data could not be deleted.
            ConfigurationBackupError: The settings could not be backed up;
                nothing was removed.
        """
        account = profile.account
        if self.status_of(account).is_active:
            raise AccountStillSyncingError(
                f"Stop synchronizing '{profile.display_name}' before removing it."
            )

        self.back_up(f"before removing account '{profile.display_name}'")

        revoker = self.revokers.get(account.provider)
        if revoke_access and revoker is not None:
            revoker.revoke(account, on_revoked)

        try:
            self.cleanups[account.provider].remove_account_data(account)
        except (OSError, ValueError) as error:
            raise AccountDataRemovalError(
                f"The sign-in data of '{profile.display_name}' could not be "
                f"removed: {error}. The account was kept; try again."
            ) from error
        self._forget_secrets(profile)
        self.repository.remove(profile.id)
        _log.info("Account %s removed; its local files were kept", profile.id)

    def _forget_secrets(self, profile: AccountProfile) -> None:
        if self.credentials is None:
            return
        try:
            self.credentials.delete_account(profile.id)
        except CredentialStoreUnavailableError:
            # Without a keyring nothing could have been stored in it.
            return
        except CredentialStoreError as error:
            raise AccountDataRemovalError(
                f"The secrets of '{profile.display_name}' could not be removed "
                f"from {self.credentials.description}: {error} The account was "
                "kept; try again."
            ) from error
