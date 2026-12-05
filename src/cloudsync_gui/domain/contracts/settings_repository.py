"""Persistence contract for application-wide preferences."""

from abc import ABC, abstractmethod

from cloudsync_gui.domain.models.settings import ApplicationSettings


class SettingsRepository(ABC):
    @abstractmethod
    def load(self) -> ApplicationSettings:
        """Return saved preferences or defaults when none exist."""

    @abstractmethod
    def save(self, settings: ApplicationSettings) -> None:
        """Persist preferences, refusing to overwrite invalid data."""
