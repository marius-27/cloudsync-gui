"""The user explicitly requests menu registration."""

from PySide6.QtWidgets import QApplication
from pytestqt.qtbot import QtBot

from cloudsync_gui.presentation.application import configure_application
from cloudsync_gui.presentation.views import MainWindow


def test_menu_registration_is_explicit(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    with qtbot.waitSignal(window.register_desktop_requested):
        window.register_desktop_action.trigger()


def test_application_icon_is_available(qapp: QApplication) -> None:
    configure_application(qapp)
    assert not qapp.windowIcon().isNull()
