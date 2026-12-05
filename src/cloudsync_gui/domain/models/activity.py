"""An event recorded in the synchronization activity history."""

from dataclasses import dataclass
from datetime import datetime

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.account import AccountId
from cloudsync_gui.domain.models.provider import ProviderType

SYNC_COMPLETED = "sync.completed"
"""The kind of event recorded when a synchronization run has finished."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ActivityEvent:
    """An account event at an unambiguous point in time."""

    occurred_at: datetime
    account_id: AccountId
    provider: ProviderType
    kind: str
    message: str

    def __post_init__(self) -> None:
        if self.occurred_at.utcoffset() is None:
            raise DomainValidationError("Activity time must be timezone-aware")
        if not self.kind.strip() or not self.message.strip():
            raise DomainValidationError("Activity kind and message cannot be empty")
