"""Private application preferences persist without replacing invalid data."""

import stat
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import (
    ApplicationSettings,
    Language,
    NotificationPreferences,
    Theme,
)
from cloudsync_gui.infrastructure.persistence.settings import (
    SettingsStorageError,
    TomlSettingsRepository,
)


def test_round_trip_defaults_and_permissions(tmp_path: Path) -> None:
    path = tmp_path / "private" / "settings.toml"
    store = TomlSettingsRepository(path)
    assert store.load() == ApplicationSettings()
    assert not path.exists()
    expected = ApplicationSettings(
        theme=Theme.DARK,
        language=Language.ROMANIAN,
        notifications=NotificationPreferences(
            errors=True, warnings=False, completed=False
        ),
        single_instance=False,
    )
    store.save(expected)
    assert TomlSettingsRepository(path).load() == expected
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700


@pytest.mark.parametrize(
    "content",
    [
        'version = 1\ntheme = "invalid"\n',
        'version = 1\n[notifications]\nerrors = "yes"\n',
        'version = 1\nsingle_instance = "no"\n',
        "version = 2\n",
        "version = 1\nunknown = 3\n",
        "version = 1\n[notifications]\nfuture_option = true\n",
        "not valid toml [",
    ],
)
def test_invalid_or_future_data_is_not_overwritten(
    tmp_path: Path, content: str
) -> None:
    path = tmp_path / "settings.toml"
    path.write_text(content)
    store = TomlSettingsRepository(path)
    with pytest.raises(SettingsStorageError):
        store.load()
    with pytest.raises(SettingsStorageError):
        store.save(ApplicationSettings())
    assert path.read_text() == content


def test_missing_optional_fields_use_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.toml"
    path.write_text('version = 1\ntheme = "light"\n')
    settings = TomlSettingsRepository(path).load()
    assert settings.theme is Theme.LIGHT
    assert settings.language is Language.SYSTEM
    assert settings.notifications == NotificationPreferences()
    assert settings.single_instance is True


def test_symlink_settings_are_not_read_or_replaced(tmp_path: Path) -> None:
    target = tmp_path / "target.toml"
    target.write_text('version = 1\ntheme = "dark"\n')
    path = tmp_path / "settings.toml"
    path.symlink_to(target)
    store = TomlSettingsRepository(path)
    with pytest.raises(SettingsStorageError):
        store.save(ApplicationSettings())
    assert path.is_symlink()
    assert target.read_text() == 'version = 1\ntheme = "dark"\n'
