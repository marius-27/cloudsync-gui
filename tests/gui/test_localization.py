"""The interface language is chosen once and its catalogue is installed."""

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from importlib.resources import files
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QTranslator
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QApplication,
    QDialogButtonBox,
    QLineEdit,
    QMenu,
    QWizard,
)

from cloudsync_gui.domain.models import Language, SyncDirection
from cloudsync_gui.presentation import localization
from cloudsync_gui.presentation.dialogs.deletion_limit_dialog import DeletionLimitDialog
from cloudsync_gui.presentation.localization import (
    install_translations,
    resolve_language,
)
from cloudsync_gui.presentation.views import MainWindow
from tests.gui.test_direction_dialog import profile

BOTH = (Language.ENGLISH, Language.ROMANIAN)


@pytest.mark.parametrize(
    ("choice", "system", "available", "shown"),
    [
        (Language.SYSTEM, ["ro-RO", "en-US"], BOTH, Language.ROMANIAN),
        (Language.SYSTEM, ["ro_RO"], BOTH, Language.ROMANIAN),
        (Language.SYSTEM, ["de-DE", "en-GB"], BOTH, Language.ENGLISH),
        (Language.SYSTEM, ["ro-RO"], (Language.ENGLISH,), Language.ENGLISH),
        (Language.SYSTEM, ["de-DE"], BOTH, Language.ENGLISH),
        (Language.SYSTEM, [], BOTH, Language.ENGLISH),
        (Language.ENGLISH, ["ro-RO"], BOTH, Language.ENGLISH),
        (Language.ROMANIAN, ["en-US"], BOTH, Language.ROMANIAN),
        (Language.ROMANIAN, ["ro-RO"], (Language.ENGLISH,), Language.ENGLISH),
    ],
)
def test_resolves_the_language_to_show(
    choice: Language,
    system: list[str],
    available: tuple[Language, ...],
    shown: Language,
) -> None:
    assert resolve_language(choice, system, available) is shown


@pytest.fixture
def translated(qapp: QApplication) -> Iterator[QApplication]:
    yield qapp
    for translator in qapp.findChildren(QTranslator):
        qapp.removeTranslator(translator)
        translator.setParent(None)


def test_english_catalogue_gives_plural_forms(translated: QApplication) -> None:
    assert install_translations(translated, Language.ENGLISH) is Language.ENGLISH

    def uploaded(count: int) -> str:
        return QCoreApplication.translate("labels", "%n file(s) uploaded", "", count)

    assert [uploaded(n) for n in (0, 1, 2)] == [
        "0 files uploaded",
        "1 file uploaded",
        "2 files uploaded",
    ]


def test_plural_reaches_the_window_texts(translated: QApplication) -> None:
    install_translations(translated, Language.ENGLISH)
    window = MainWindow()
    try:
        window.show_open_conflicts(1)
        assert window.statusBar().currentMessage() == (
            "1 file was changed on both sides and needs a decision: File > Conflicts."
        )
        window.show_open_conflicts(3)
        assert (
            window.statusBar()
            .currentMessage()
            .startswith("3 files were changed on both sides and need a decision")
        )
    finally:
        window.deleteLater()


def test_untranslated_plural_still_shows_the_count(qapp: QApplication) -> None:
    assert not qapp.findChildren(QTranslator)
    text = QCoreApplication.translate("labels", "%n file(s) uploaded", "", 4)
    assert text == "4 file(s) uploaded"


def test_every_available_language_has_a_compiled_catalogue() -> None:
    folder = files("cloudsync_gui").joinpath("assets", "translations")
    for language in localization.AVAILABLE_LANGUAGES:
        name = f"{localization.CATALOGUE_PREFIX}_{language.value}.qm"
        assert folder.joinpath(name).is_file(), name
        assert language in localization.LANGUAGE_NAMES


def test_romanian_plurals_follow_its_three_forms(translated: QApplication) -> None:
    assert install_translations(translated, Language.ROMANIAN) is Language.ROMANIAN

    def uploaded(count: int) -> str:
        return QCoreApplication.translate("labels", "%n file(s) uploaded", "", count)

    assert [uploaded(n) for n in (1, 2, 19, 20, 101, 120)] == [
        "1 fișier încărcat",
        "2 fișiere încărcate",
        "19 fișiere încărcate",
        "20 de fișiere încărcate",
        "101 fișiere încărcate",
        "120 de fișiere încărcate",
    ]


@pytest.mark.parametrize(
    ("language", "suffixes"),
    [
        (Language.ENGLISH, [" item", " items", " items"]),
        (Language.ROMANIAN, [" element", " elemente", " de elemente"]),
    ],
)
def test_deletion_limit_suffix_agrees_with_the_value(
    translated: QApplication, language: Language, suffixes: list[str]
) -> None:
    install_translations(translated, language)
    dialog = DeletionLimitDialog(profile(SyncDirection.BIDIRECTIONAL))
    try:
        shown = []
        for value in (1, 2, 1000):
            dialog.limit.setValue(value)
            shown.append(dialog.limit.suffix())
        assert shown == suffixes
    finally:
        dialog.deleteLater()


def test_romanian_qt_buttons(translated: QApplication) -> None:
    install_translations(translated, Language.ROMANIAN)
    buttons = QDialogButtonBox.StandardButton
    box = QDialogButtonBox(buttons.Ok | buttons.Cancel | buttons.Yes | buttons.No)
    wizard = QWizard()
    try:
        assert {box.button(b).text() for b in (buttons.Cancel, buttons.Yes)} == {
            "Renunță",
            "&Da",
        }
        assert wizard.buttonText(QWizard.WizardButton.NextButton) == "Î&nainte >"
    finally:
        box.deleteLater()
        wizard.deleteLater()


def _mnemonics(actions: list[QAction]) -> list[str]:
    keys = []
    for action in actions:
        found = re.search(r"&(\w)", action.text())
        if found:
            keys.append(found.group(1).lower())
    return keys


@pytest.mark.parametrize("language", list(localization.AVAILABLE_LANGUAGES))
def test_menu_access_keys_are_unique(
    translated: QApplication, language: Language
) -> None:
    install_translations(translated, language)
    window = MainWindow()
    try:
        bar = window.menuBar()
        menus = [bar, *window.findChildren(QMenu)]
        for menu in menus:
            keys = _mnemonics(menu.actions())
            assert len(keys) == len(set(keys)), (language, keys)
    finally:
        window.deleteLater()


class _Spy(QTranslator):
    """Records what Qt asks to translate; translates nothing itself."""

    def __init__(self) -> None:
        super().__init__()
        self.asked: set[tuple[str, str]] = set()

    def translate(
        self,
        context: str,
        source_text: str,
        disambiguation: str | None = None,
        n: int = -1,
    ) -> str | None:
        self.asked.add((context, source_text))
        return None


@pytest.mark.parametrize(
    "code",
    [lang.value for lang in localization.AVAILABLE_LANGUAGES if lang.value != "en"],
)
def test_qt_catalogue_matches_what_qt_asks(qapp: QApplication, code: str) -> None:
    """Written by hand, so each text must be one Qt really asks for, and back."""
    path = Path(__file__).resolve().parents[2] / "translations" / f"qt_{code}.ts"
    catalogue = {
        (context.findtext("name", ""), message.findtext("source", ""))
        for context in ET.parse(path).getroot().iter("context")
        for message in context.iter("message")
    }
    spy = _Spy()
    qapp.installTranslator(spy)
    buttons = QDialogButtonBox.StandardButton
    box = QDialogButtonBox(
        buttons.Ok | buttons.Cancel | buttons.Close | buttons.Yes | buttons.No
    )
    wizard = QWizard()
    field = QLineEdit("text")
    try:
        wizard.show()
        field.createStandardContextMenu().deleteLater()
    finally:
        qapp.removeTranslator(spy)
        for widget in (box, wizard, field):
            widget.hide()
            widget.deleteLater()
    contexts = {context for context, _ in catalogue}
    asked = {pair for pair in spy.asked if pair[0] in contexts}
    assert catalogue == asked
