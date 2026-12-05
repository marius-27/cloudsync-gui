"""Application-wide Qt settings."""

from importlib.metadata import version
from importlib.resources import files

from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication

from cloudsync_gui.presentation.themes import Theme, apply_theme

APP_ID = "cloudsync-gui"
"""Technical name: config folders, the .desktop file and the Wayland app id."""

APP_DISPLAY_NAME = "CloudSync GUI"
"""Name shown to the user, for example in window titles."""


def configure_application(app: QApplication) -> None:
    """Give the Qt application its identity, style and default theme.

    Qt uses these values for the paths returned by ``QStandardPaths``, for
    window titles, and on Wayland to match windows with the application's
    .desktop entry (icon and name in the panel).
    """
    app.setApplicationName(APP_ID)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setApplicationVersion(version("cloudsync-gui"))
    app.setDesktopFileName(APP_ID)
    icon_data = (
        files("cloudsync_gui").joinpath("assets", "cloudsync-gui.svg").read_bytes()
    )
    pixmap = QPixmap()
    if pixmap.loadFromData(icon_data, "SVG"):
        app.setWindowIcon(QIcon(pixmap))

    # Fusion looks the same on KDE, GNOME and COSMIC, in light and dark mode.
    app.setStyle("Fusion")
    apply_theme(app, Theme.SYSTEM)
