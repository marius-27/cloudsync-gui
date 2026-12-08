"""Application-wide preferences, independent of any desktop toolkit."""

from dataclasses import dataclass, field
from enum import StrEnum

from cloudsync_gui.domain.errors import DomainValidationError


class Theme(StrEnum):
    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


class Language(StrEnum):
    SYSTEM = "system"
    ENGLISH = "en"
    ROMANIAN = "ro"


@dataclass(frozen=True, slots=True, kw_only=True)
class NotificationPreferences:
    """Whether each kind of desktop notification is shown."""

    errors: bool = True
    warnings: bool = True
    completed: bool = True

    def __post_init__(self) -> None:
        if any(
            type(value) is not bool
            for value in (self.errors, self.warnings, self.completed)
        ):
            raise DomainValidationError("Notification preferences must be boolean")


@dataclass(frozen=True, slots=True, kw_only=True)
class ApplicationSettings:
    """Preferences shared across accounts.

    ``single_instance``: starting the application again shows the window
    already open instead of running a second copy.
    """

    theme: Theme = Theme.SYSTEM
    language: Language = Language.SYSTEM
    notifications: NotificationPreferences = field(
        default_factory=NotificationPreferences
    )
    single_instance: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.theme, Theme):
            raise DomainValidationError("Invalid application theme")
        if not isinstance(self.language, Language):
            raise DomainValidationError("Invalid application language")
        if not isinstance(self.notifications, NotificationPreferences):
            raise DomainValidationError("Invalid notification preferences")
        if type(self.single_instance) is not bool:
            raise DomainValidationError("Single instance must be boolean")
