"""Color themes."""

import pytest
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QApplication

from cloudsync_gui.presentation.application import configure_application
from cloudsync_gui.presentation.themes import (
    STYLESHEET,
    Theme,
    apply_theme,
    dark_palette,
    light_palette,
)


def window_lightness(app: QApplication) -> int:
    return app.palette().window().color().lightness()


def test_dark_theme_uses_dark_palette(qapp: QApplication) -> None:
    apply_theme(qapp, Theme.DARK)
    assert window_lightness(qapp) < 100
    assert qapp.palette().text().color().lightness() > 200


def test_light_theme_uses_light_palette(qapp: QApplication) -> None:
    apply_theme(qapp, Theme.LIGHT)
    assert window_lightness(qapp) > 200
    assert qapp.palette().text().color().lightness() < 100


def test_system_theme_restores_platform_palette(qapp: QApplication) -> None:
    apply_theme(qapp, Theme.SYSTEM)
    system = window_lightness(qapp)

    apply_theme(qapp, Theme.DARK)
    apply_theme(qapp, Theme.SYSTEM)

    assert window_lightness(qapp) == system


@pytest.mark.parametrize("theme", list(Theme))
def test_every_theme_applies_shared_stylesheet(
    qapp: QApplication, theme: Theme
) -> None:
    apply_theme(qapp, theme)
    assert qapp.styleSheet() == STYLESHEET


@pytest.mark.parametrize("palette", [light_palette(), dark_palette()])
def test_text_contrasts_with_background(palette: QPalette) -> None:
    for background, text in [
        (QPalette.ColorRole.Window, QPalette.ColorRole.WindowText),
        (QPalette.ColorRole.Base, QPalette.ColorRole.Text),
        (QPalette.ColorRole.Button, QPalette.ColorRole.ButtonText),
    ]:
        difference = abs(
            palette.color(background).lightness() - palette.color(text).lightness()
        )
        assert difference > 150


def test_application_uses_fusion_style(qapp: QApplication) -> None:
    configure_application(qapp)
    # A style sheet wraps the style in a proxy with no name, so look underneath.
    qapp.setStyleSheet("")
    assert qapp.style().name().lower() == "fusion"


def test_stored_theme_values_never_change() -> None:
    assert [theme.value for theme in Theme] == ["system", "light", "dark"]
