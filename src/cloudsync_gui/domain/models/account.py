"""A cloud account connected to the application."""

from dataclasses import dataclass
from typing import NewType

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.domain.models.sync_target import SyncTarget

AccountId = NewType("AccountId", str)
"""Unique, stable identifier of an account profile."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CloudAccount:
    """One account of one cloud service, with what it synchronizes (FR-01)."""

    id: AccountId
    display_name: str
    provider: ProviderType
    sync_target: SyncTarget

    def __post_init__(self) -> None:
        if not self.id.strip():
            raise DomainValidationError("Account id must not be empty")
        if not self.display_name.strip():
            raise DomainValidationError("Account display name must not be empty")
