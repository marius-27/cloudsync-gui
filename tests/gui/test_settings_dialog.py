"""Theme preferences are changed only after accepting the settings dialog."""

from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import Theme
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
