"""Application preferences are typed and default to current behavior."""

from dataclasses import FrozenInstanceError, replace

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    ApplicationSettings,
    Language,
    NotificationPreferences,
    Theme,
)
from cloudsync_gui.presentation.themes import Theme as PresentationTheme


def test_defaults_and_immutable_updates() -> None:
    settings = ApplicationSettings()
    assert settings.theme is Theme.SYSTEM
    assert settings.language is Language.SYSTEM
    assert settings.notifications == NotificationPreferences()
    assert settings.notifications.errors and settings.notifications.warnings
    assert settings.notifications.completed
    assert settings.single_instance is True
    assert PresentationTheme is Theme
    updated = replace(settings, language=Language.ROMANIAN, theme=Theme.DARK)
    assert updated.language is Language.ROMANIAN
    assert settings.language is Language.SYSTEM
    with pytest.raises(FrozenInstanceError):
        settings.theme = Theme.LIGHT  # type: ignore[misc]


@pytest.mark.parametrize("value", [1, "yes", None])
def test_notification_options_require_bool(value: object) -> None:
    with pytest.raises(DomainValidationError):
        NotificationPreferences(errors=value)  # type: ignore[arg-type]


def test_rejects_untyped_settings() -> None:
    with pytest.raises(DomainValidationError):
        ApplicationSettings(theme="dark")  # type: ignore[arg-type]
    with pytest.raises(DomainValidationError):
        ApplicationSettings(language="ro")  # type: ignore[arg-type]
    with pytest.raises(DomainValidationError):
        ApplicationSettings(notifications={})  # type: ignore[arg-type]
    with pytest.raises(DomainValidationError):
        ApplicationSettings(single_instance=1)  # type: ignore[arg-type]
