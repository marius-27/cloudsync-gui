"""A cloud account connected to the application."""

import re
from dataclasses import dataclass
from typing import NewType

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.provider import ProviderType, minimum_sync_interval
from cloudsync_gui.domain.models.sync_target import SyncTarget

AccountId = NewType("AccountId", str)
"""Unique, stable identifier of an account profile."""

_SAFE_ACCOUNT_ID = re.compile(r"[A-Za-z0-9_-]+")
"""The id names the account's folders, which are deleted with the account,
so it can never contain "/", ".." or anything else that leaves them."""


def is_safe_account_id(value: str) -> bool:
    """Whether ``value`` may be used as an account id (and folder name)."""
    return _SAFE_ACCOUNT_ID.fullmatch(value) is not None


@dataclass(frozen=True, slots=True, kw_only=True)
class CloudAccount:
    """One account of one cloud service, with what it synchronizes (FR-01)."""

    id: AccountId
    display_name: str
    provider: ProviderType
    sync_target: SyncTarget

    def __post_init__(self) -> None:
        if not is_safe_account_id(self.id):
            raise DomainValidationError(
                "Account id may only contain letters, digits, '-' and '_'"
            )
        if not self.display_name.strip():
            raise DomainValidationError("Account display name must not be empty")
        minimum = minimum_sync_interval(self.provider)
        if self.sync_target.interval_seconds < minimum:
            raise DomainValidationError(
                f"The interval must be at least {minimum // 60} minutes for this "
                "service"
            )
