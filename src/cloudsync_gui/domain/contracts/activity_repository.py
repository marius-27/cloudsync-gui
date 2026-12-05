"""Persistence contract for synchronization activity."""

from abc import ABC, abstractmethod
from datetime import datetime

from cloudsync_gui.domain.models.account import AccountId
from cloudsync_gui.domain.models.activity import ActivityEvent
from cloudsync_gui.domain.models.provider import ProviderType


class ActivityRepository(ABC):
    """Store and retrieve activity independently of its storage format."""

    @abstractmethod
    def append(self, event: ActivityEvent) -> None:
        """Persist one event."""

    @abstractmethod
    def recent(
        self, *, limit: int = 100, provider: ProviderType | None = None
    ) -> list[ActivityEvent]:
        """Return the most recently recorded events, newest first."""

    @abstractmethod
    def last_completed(self) -> dict[AccountId, datetime]:
        """Return when each account last completed a synchronization."""
