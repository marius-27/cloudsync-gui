"""Application-wide Qt settings."""

from importlib.metadata import version

from PySide6.QtWidgets import QApplication

APP_ID = "cloudsync-gui"
"""Technical name: config folders, the .desktop file and the Wayland app id."""

APP_DISPLAY_NAME = "CloudSync GUI"
"""Name shown to the user, for example in window titles."""


def configure_application(app: QApplication) -> None:
    """Give the Qt application its identity.

    Qt uses these values for the paths returned by ``QStandardPaths``, for
    window titles, and on Wayland to match windows with the application's
    .desktop entry (icon and name in the panel).
    """
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setApplicationVersion(version("cloudsync-gui"))
    app.setDesktopFileName(APP_ID)
