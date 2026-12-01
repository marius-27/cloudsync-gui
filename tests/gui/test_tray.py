"""Tray actions reuse the window's normal, safe quit workflow."""

from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from pytestqt.qtbot import QtBot

from cloudsync_gui.presentation.tray import ApplicationTray
from cloudsync_gui.presentation.views import MainWindow


def test_tray_has_icon_menu_and_reopens_window(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    with patch.object(QSystemTrayIcon, "show") as shown:
        tray = ApplicationTray(window)
    shown.assert_called_once()
    assert not tray.tray.icon().isNull()
    assert tray.tray.contextMenu() is tray.menu
    with patch.object(window, "showNormal") as show:
        tray.show_action.trigger()
        tray.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        tray.tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
    assert show.call_count == 2


def test_tray_quit_uses_existing_window_quit_path(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    with (
        patch.object(QSystemTrayIcon, "show"),
        patch.object(QApplication, "quit") as quit_app,
    ):
        tray = ApplicationTray(window)
        tray.quit_action.trigger()
    quit_app.assert_called_once()
