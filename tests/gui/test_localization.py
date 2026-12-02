"""The interface language is chosen once and its catalogue is installed."""

from collections.abc import Iterator
from importlib.resources import files

import pytest
from PySide6.QtCore import QCoreApplication, QTranslator
from PySide6.QtWidgets import QApplication

from cloudsync_gui.domain.models import Language
from cloudsync_gui.presentation import localization
from cloudsync_gui.presentation.localization import (
    install_translations,
    resolve_language,
)
from cloudsync_gui.presentation.views import MainWindow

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
