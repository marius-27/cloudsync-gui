"""Light, dark and system color themes (FR-12)."""

from enum import StrEnum

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QApplication

STYLESHEET = """
QListWidget#navigationSidebar {
    border: none;
    padding-top: 8px;
}
QListWidget#navigationSidebar::item {
    padding-left: 12px;
}
QLabel#accountError {
    color: #e5484d;
}
"""
"""Layout tweaks shared by every theme. Colors come from the palette."""


class Theme(StrEnum):
    """The color theme chosen by the user."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


def _palette(colors: dict[QPalette.ColorRole, str], disabled_text: str) -> QPalette:
    palette = QPalette()
    for role, color in colors.items():
        palette.setColor(role, QColor(color))
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(disabled_text))
    return palette


def light_palette() -> QPalette:
    """A neutral light palette."""
    role = QPalette.ColorRole
    return _palette(
        {
            role.Window: "#efefef",
            role.WindowText: "#1f1f1f",
            role.Base: "#ffffff",
            role.AlternateBase: "#f5f5f5",
            role.Text: "#1f1f1f",
            role.Button: "#e4e4e4",
            role.ButtonText: "#1f1f1f",
            role.Highlight: "#3d7fd9",
            role.HighlightedText: "#ffffff",
            role.ToolTipBase: "#ffffdc",
            role.ToolTipText: "#1f1f1f",
            role.PlaceholderText: "#7a7a7a",
            role.Link: "#2a6ac8",
        },
        disabled_text="#9a9a9a",
    )


def dark_palette() -> QPalette:
    """A neutral dark palette."""
    role = QPalette.ColorRole
    return _palette(
        {
            role.Window: "#232323",
            role.WindowText: "#e6e6e6",
            role.Base: "#1b1b1b",
            role.AlternateBase: "#2a2a2a",
            role.Text: "#e6e6e6",
            role.Button: "#2f2f2f",
            role.ButtonText: "#e6e6e6",
            role.Highlight: "#3d7fd9",
            role.HighlightedText: "#ffffff",
            role.ToolTipBase: "#2f2f2f",
            role.ToolTipText: "#e6e6e6",
            role.PlaceholderText: "#8a8a8a",
            role.Link: "#6ea8ff",
        },
        disabled_text="#6f6f6f",
    )


def apply_theme(app: QApplication, theme: Theme) -> None:
    """Switch the whole application to ``theme``.

    SYSTEM hands colors back to Qt, which follows the desktop's light or dark
    preference and keeps following it if the user changes it later. LIGHT and
    DARK set an explicit palette, which works on every desktop, and also tell
    Qt the preferred scheme so that platform dialogs match where supported.
    """
    hints = app.styleHints()
    if theme is Theme.SYSTEM:
        hints.unsetColorScheme()
        app.setPalette(QPalette())  # an empty palette means "platform default"
    elif theme is Theme.LIGHT:
        hints.setColorScheme(Qt.ColorScheme.Light)
        app.setPalette(light_palette())
    else:
        hints.setColorScheme(Qt.ColorScheme.Dark)
        app.setPalette(dark_palette())
    app.setStyleSheet(STYLESHEET)
