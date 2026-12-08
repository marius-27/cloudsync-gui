"""Application preferences stored in a private TOML file."""

import tomllib
from pathlib import Path
from typing import Any

import tomli_w

from cloudsync_gui.domain.contracts.settings_repository import SettingsRepository
from cloudsync_gui.domain.models.settings import (
    ApplicationSettings,
    Language,
    NotificationPreferences,
    Theme,
)
from cloudsync_gui.infrastructure.locations import application_directories
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_file,
)


class SettingsStorageError(Exception):
    """Preferences could not be read or safely saved."""


def default_settings_file() -> Path:
    return application_directories()[0] / "settings.toml"


def _settings(data: dict[str, Any]) -> ApplicationSettings:
    if set(data) - {"version", "theme", "language", "notifications", "single_instance"}:
        raise ValueError("Unknown settings fields")
    version = data.get("version")
    if type(version) is not int or version != 1:
        raise ValueError("Unsupported settings version")
    notifications = data.get("notifications", {})
    if not isinstance(notifications, dict):
        raise ValueError("Notifications must be a table")
    if set(notifications) - {"errors", "warnings", "completed"}:
        raise ValueError("Unknown notification fields")
    return ApplicationSettings(
        theme=Theme(data.get("theme", Theme.SYSTEM)),
        language=Language(data.get("language", Language.SYSTEM)),
        notifications=NotificationPreferences(
            errors=notifications.get("errors", True),
            warnings=notifications.get("warnings", True),
            completed=notifications.get("completed", True),
        ),
        single_instance=data.get("single_instance", True),
    )


class TomlSettingsRepository(SettingsRepository):
    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_settings_file()

    def load(self) -> ApplicationSettings:
        try:
            if self._path.is_symlink():
                raise OSError("Settings file is a symbolic link")
            with self._path.open("rb") as file:
                return _settings(tomllib.load(file))
        except FileNotFoundError:
            return ApplicationSettings()
        except (OSError, ValueError, TypeError) as error:
            raise SettingsStorageError(
                f"Cannot read application settings: {error}"
            ) from error

    def save(self, settings: ApplicationSettings) -> None:
        self.load()  # Never replace unreadable, newer or unrecognized data.
        content = tomli_w.dumps(
            {
                "version": 1,
                "theme": settings.theme.value,
                "language": settings.language.value,
                "single_instance": settings.single_instance,
                "notifications": {
                    "errors": settings.notifications.errors,
                    "warnings": settings.notifications.warnings,
                    "completed": settings.notifications.completed,
                },
            }
        )
        try:
            make_private_directory(self._path.parent, private_from=self._path.parent)
            write_private_file(self._path, content)
        except (OSError, ValueError) as error:
            raise SettingsStorageError(
                f"Cannot save application settings: {error}"
            ) from error
