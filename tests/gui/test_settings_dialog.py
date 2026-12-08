"""Preferences are changed only after accepting the settings dialog."""

from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import Language, NotificationPreferences, Theme
from cloudsync_gui.presentation.dialogs.settings_dialog import SettingsDialog
from cloudsync_gui.presentation.views import MainWindow
from cloudsync_gui.presentation.views.pages import Page


@pytest.mark.parametrize("theme", list(Theme))
def test_dialog_starts_with_selected_theme(qtbot: QtBot, theme: Theme) -> None:
    dialog = SettingsDialog(theme)
    qtbot.addWidget(dialog)
    assert dialog.theme is theme


@pytest.mark.parametrize("accept", [True, False])
def test_settings_page_applies_only_accepted_changes(
    qtbot: QtBot, accept: bool
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    window.navigate_to(Page.SETTINGS)
    changes: list[str] = []
    window.theme_changed.connect(changes.append)

    def choose(dialog: SettingsDialog) -> int:
        dialog.theme_choice.setCurrentIndex(
            dialog.theme_choice.findData(Theme.DARK.value)
        )
        return (
            QDialog.DialogCode.Accepted.value
            if accept
            else QDialog.DialogCode.Rejected.value
        )

    with patch.object(SettingsDialog, "exec", choose):
        window.settings_page.edit_button.click()
    assert changes == ([Theme.DARK.value] if accept else [])
    assert window.theme_actions[Theme.DARK].isChecked() is accept


def test_dialog_shows_and_returns_notification_preferences(qtbot: QtBot) -> None:
    shown = NotificationPreferences(errors=True, warnings=False, completed=False)
    dialog = SettingsDialog(Theme.SYSTEM, shown)
    qtbot.addWidget(dialog)
    assert dialog.notifications == shown
    dialog.notify_errors.setChecked(False)
    dialog.notify_completed.setChecked(True)
    assert dialog.notifications == NotificationPreferences(
        errors=False, warnings=False, completed=True
    )


@pytest.mark.parametrize("accept", [True, False])
def test_notification_changes_apply_only_when_accepted(
    qtbot: QtBot, accept: bool
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    changes: list[NotificationPreferences] = []
    window.notification_preferences_changed.connect(changes.append)
    themes: list[str] = []
    window.theme_changed.connect(themes.append)

    def choose(dialog: SettingsDialog) -> int:
        dialog.notify_warnings.setChecked(False)
        return (
            QDialog.DialogCode.Accepted.value
            if accept
            else QDialog.DialogCode.Rejected.value
        )

    with patch.object(SettingsDialog, "exec", choose):
        window.show_settings_dialog()
    quiet = NotificationPreferences(warnings=False)
    assert changes == ([quiet] if accept else [])
    assert window.notification_preferences == (
        quiet if accept else NotificationPreferences()
    )
    assert themes == []


def test_unchanged_preferences_are_not_announced(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    changes: list[NotificationPreferences] = []
    window.notification_preferences_changed.connect(changes.append)
    window.set_notification_preferences(NotificationPreferences())
    assert changes == []


def test_language_lists_system_and_each_catalogue(qtbot: QtBot) -> None:
    dialog = SettingsDialog(Theme.SYSTEM)
    qtbot.addWidget(dialog)
    choices = [
        dialog.language_choice.itemData(i)
        for i in range(dialog.language_choice.count())
    ]
    assert choices == [
        Language.SYSTEM.value,
        Language.ENGLISH.value,
        Language.ROMANIAN.value,
    ]
    assert dialog.language is Language.SYSTEM


def test_language_saved_by_another_version_stays_selected(qtbot: QtBot) -> None:
    with patch(
        "cloudsync_gui.presentation.dialogs.settings_dialog.AVAILABLE_LANGUAGES",
        (Language.ENGLISH,),
    ):
        dialog = SettingsDialog(Theme.SYSTEM, language=Language.ROMANIAN)
    qtbot.addWidget(dialog)
    assert dialog.language is Language.ROMANIAN


@pytest.mark.parametrize("accept", [True, False])
def test_language_change_applies_only_when_accepted(qtbot: QtBot, accept: bool) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    changes: list[Language] = []
    window.language_changed.connect(changes.append)

    def choose(dialog: SettingsDialog) -> int:
        dialog.language_choice.setCurrentIndex(
            dialog.language_choice.findData(Language.ENGLISH.value)
        )
        return (
            QDialog.DialogCode.Accepted.value
            if accept
            else QDialog.DialogCode.Rejected.value
        )

    with patch.object(SettingsDialog, "exec", choose):
        window.show_settings_dialog()
    assert changes == ([Language.ENGLISH] if accept else [])
    assert window.language is (Language.ENGLISH if accept else Language.SYSTEM)


@pytest.mark.parametrize("enabled", [True, False])
def test_dialog_shows_and_returns_single_instance(qtbot: QtBot, enabled: bool) -> None:
    dialog = SettingsDialog(Theme.SYSTEM, single_instance=enabled)
    qtbot.addWidget(dialog)
    assert dialog.single_instance is enabled
    dialog.single_instance_box.setChecked(not enabled)
    assert dialog.single_instance is not enabled


@pytest.mark.parametrize("accept", [True, False])
def test_single_instance_change_applies_only_when_accepted(
    qtbot: QtBot, accept: bool
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.single_instance is True
    changes: list[bool] = []
    window.single_instance_changed.connect(changes.append)

    def choose(dialog: SettingsDialog) -> int:
        assert dialog.single_instance is True
        dialog.single_instance_box.setChecked(False)
        return (
            QDialog.DialogCode.Accepted.value
            if accept
            else QDialog.DialogCode.Rejected.value
        )

    with patch.object(SettingsDialog, "exec", choose):
        window.show_settings_dialog()
    assert changes == ([False] if accept else [])
    assert window.single_instance is not accept


def test_unchanged_single_instance_is_not_announced(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    changes: list[bool] = []
    window.single_instance_changed.connect(changes.append)
    window.set_single_instance(True)
    assert changes == []
