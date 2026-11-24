"""Qt application setup."""

from importlib.metadata import version

from PySide6.QtWidgets import QApplication

from cloudsync_gui.presentation.application import (
    APP_DISPLAY_NAME,
    APP_ID,
    configure_application,
)


def test_configure_application_sets_identity(qapp: QApplication) -> None:
    configure_application(qapp)

    assert qapp.applicationName() == APP_ID
    assert qapp.applicationDisplayName() == APP_DISPLAY_NAME
    assert qapp.applicationVersion() == version("cloudsync-gui")
    assert qapp.desktopFileName() == APP_ID
