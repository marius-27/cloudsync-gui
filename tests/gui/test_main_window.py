"""The main window."""

from unittest.mock import patch

import pytest
from pytestqt.qtbot import QtBot

from cloudsync_gui.presentation.views import MainWindow
from cloudsync_gui.presentation.views.main_window import DEFAULT_SIZE, MINIMUM_SIZE


@pytest.fixture
def window(qtbot: QtBot) -> MainWindow:
    window = MainWindow()
    qtbot.addWidget(window)
    return window


def test_has_default_and_minimum_size(window: MainWindow) -> None:
    assert window.size() == DEFAULT_SIZE
    assert window.minimumSize() == MINIMUM_SIZE


def test_has_file_and_help_menus(window: MainWindow) -> None:
    titles = [action.text() for action in window.menuBar().actions()]
    assert titles == ["&File", "&Help"]


def test_shows_empty_state(window: MainWindow) -> None:
    central = window.centralWidget()
    assert central is not None
    assert central.objectName() == "emptyStateLabel"


def test_status_bar_says_ready(window: MainWindow) -> None:
    assert window.statusBar().currentMessage() == "Ready"


def test_quit_action_quits_the_application(qtbot: QtBot) -> None:
    # The action is connected when the window is built, so patch before that.
    with patch("PySide6.QtWidgets.QApplication.quit") as quit_app:
        window = MainWindow()
        qtbot.addWidget(window)
        window.quit_action.trigger()
    quit_app.assert_called_once()


def test_about_action_opens_about_box(window: MainWindow) -> None:
    with patch("PySide6.QtWidgets.QMessageBox.about") as about:
        window.about_action.trigger()
    about.assert_called_once()
    assert "CloudSync GUI" in about.call_args.args[2]
