"""The language of the user interface (D34).

The source texts are English. Each supported language has a compiled Qt
catalogue, ``assets/translations/cloudsync_gui_<code>.qm``, built from
``translations/cloudsync_gui_<code>.ts`` by ``scripts/update_translations.py``.
The English catalogue holds only the plural forms ("1 file", "2 files").

The language is chosen once, at start-up: a change in the settings applies
after a restart. Dates, numbers and sizes keep following the system's
regional formats.
"""

from collections.abc import Iterable
from importlib.resources import as_file, files

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QLocale, QTranslator

from cloudsync_gui.domain.models import Language

AVAILABLE_LANGUAGES: tuple[Language, ...] = (Language.ENGLISH,)
"""Languages with a catalogue, in the order the settings list them."""

LANGUAGE_NAMES: dict[Language, str] = {
    Language.ENGLISH: "English",
    Language.ROMANIAN: "Română",
}
"""Each language's name in itself, so anyone can find their own."""

FALLBACK_LANGUAGE = Language.ENGLISH

CATALOGUE_PREFIX = "cloudsync_gui"


def resolve_language(
    choice: Language,
    ui_languages: Iterable[str],
    available: Iterable[Language] = AVAILABLE_LANGUAGES,
) -> Language:
    """The language to show: the chosen one, or the system's first supported.

    ``ui_languages`` are the system's preferred languages, most wanted first,
    as BCP 47 tags (``ro-RO``) or locale names (``ro_RO``).
    """
    supported = tuple(available)
    if choice is not Language.SYSTEM:
        return choice if choice in supported else FALLBACK_LANGUAGE
    by_code = {language.value: language for language in supported}
    for tag in ui_languages:
        code = tag.replace("_", "-").split("-")[0].lower()
        if code in by_code:
            return by_code[code]
    return FALLBACK_LANGUAGE


def install_translations(app: QCoreApplication, choice: Language) -> Language:
    """Install the catalogues for ``choice`` and return the language shown.

    Qt's own texts (standard buttons, file dialogs) come from the catalogues
    shipped with Qt, when it has one for the language.
    """
    language = resolve_language(choice, QLocale.system().uiLanguages())
    ours = QTranslator(app)
    resource = (
        files("cloudsync_gui")
        .joinpath("assets", "translations")
        .joinpath(f"{CATALOGUE_PREFIX}_{language.value}.qm")
    )
    with as_file(resource) as path:
        if ours.load(str(path)):
            app.installTranslator(ours)
    qt = QTranslator(app)
    if qt.load(
        QLocale(language.value),
        "qtbase",
        "_",
        QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath),
    ):
        app.installTranslator(qt)
    return language
