"""Every interface text reaches the translation catalogues (D34).

pyside6-lupdate reads the code as text: it finds a text only when the call
names its context literally, and it takes ``obj.tr`` to mean a context named
after ``obj``. These checks keep the code in the shapes it understands, so a
text cannot silently stay untranslated.
"""

import ast
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cloudsync_gui.presentation.localization import AVAILABLE_LANGUAGES

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "src" / "cloudsync_gui"
SCRIPT = ROOT / "scripts" / "update_translations.py"
ENGLISH = ROOT / "translations" / "cloudsync_gui_en.ts"


def _calls() -> list[tuple[Path, ast.Call, str, ast.expr]]:
    """Every ``x.tr(...)`` and ``x.translate(...)``: file, call, name, ``x``."""
    found: list[tuple[Path, ast.Call, str, ast.expr]] = []
    for path in sorted(SOURCES.rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("tr", "translate")
            ):
                found.append((path, node, node.func.attr, node.func.value))
    return found


def _where(path: Path, node: ast.AST) -> str:
    return f"{path.relative_to(ROOT)}:{getattr(node, 'lineno', '?')}"


def _literal(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def test_translation_calls_name_their_context_and_text_literally() -> None:
    wrong: list[str] = []
    for path, call, name, receiver in _calls():
        if name == "tr":
            if not (isinstance(receiver, ast.Name) and receiver.id == "self"):
                wrong.append(f"{_where(path, call)}: tr() on {ast.unparse(receiver)}")
            elif not call.args or not _literal(call.args[0]):
                wrong.append(f"{_where(path, call)}: tr() of a variable")
        elif ast.unparse(receiver) == "QCoreApplication" and (
            len(call.args) < 2 or not all(map(_literal, call.args[:2]))
        ):
            wrong.append(f"{_where(path, call)}: translate() without literals")
    assert wrong == []


def test_no_local_tr_helpers() -> None:
    helpers = [
        _where(path, node)
        for path in sorted(SOURCES.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef) and node.name in ("tr", "_tr")
    ]
    assert helpers == []


def test_counted_texts_use_plural_forms() -> None:
    """``(s)`` texts take a count, so each language can agree with it."""
    wrong: list[str] = []
    for path, call, name, _receiver in _calls():
        position, count_position = (0, 2) if name == "tr" else (1, 3)
        if len(call.args) <= position or not _literal(call.args[position]):
            continue
        text = str(ast.literal_eval(call.args[position]))
        if "(s)" in text and len(call.args) <= count_position:
            wrong.append(f"{_where(path, call)}: {text}")
    assert wrong == []


def test_catalogues_are_up_to_date() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_script_and_application_know_the_same_languages() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    (assignment,) = [
        node
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign)
        and any(getattr(t, "id", "") == "LANGUAGES" for t in node.targets)
    ]
    codes = ast.literal_eval(assignment.value)
    assert set(codes) == {language.value for language in AVAILABLE_LANGUAGES}


@pytest.fixture(scope="module")
def english() -> ET.Element:
    return ET.parse(ENGLISH).getroot()


def test_english_catalogue_has_every_plural_form(english: ET.Element) -> None:
    plurals = english.findall(".//message[@numerus='yes']")
    assert plurals
    for message in plurals:
        translation = message.find("translation")
        assert translation is not None
        forms = [form.text or "" for form in translation.findall("numerusform")]
        source = message.findtext("source", "")
        assert translation.get("type") is None, source
        assert len(forms) == 2, source
        assert all(("%n" in form) == ("%n" in source) for form in forms), source
        assert "(s)" not in "".join(forms), source


def test_english_catalogue_keeps_the_placeholders(english: ET.Element) -> None:
    for message in english.findall(".//message[@numerus='yes']"):
        source = message.findtext("source", "")
        wanted = sorted(re.findall(r"\{\w+\}", source))
        for form in message.iter("numerusform"):
            assert sorted(re.findall(r"\{\w+\}", form.text or "")) == wanted, source


PLURAL_FORMS = {"ro": 3}
"""Plural forms per language, as Qt counts them (Romanian: 1, few, many)."""

TRANSLATED = sorted(
    language.value for language in AVAILABLE_LANGUAGES if language.value != "en"
)


def _shape(text: str) -> tuple[list[str], bool, bool]:
    """What a translation must keep: placeholders, the count, an access key."""
    return (
        sorted(re.findall(r"\{\w+\}", text)),
        "%n" in text,
        re.search(r"&\w", text) is not None,
    )


@pytest.mark.parametrize("code", TRANSLATED)
def test_catalogue_is_fully_translated(code: str) -> None:
    root = ET.parse(ROOT / "translations" / f"cloudsync_gui_{code}.ts").getroot()
    problems: list[str] = []
    for message in root.iter("message"):
        source = message.findtext("source", "")
        translation = message.find("translation")
        assert translation is not None, source
        if translation.get("type") is not None:
            problems.append(f"not translated: {source}")
            continue
        if message.get("numerus") == "yes":
            texts = [form.text or "" for form in translation.findall("numerusform")]
            if len(texts) != PLURAL_FORMS[code]:
                problems.append(f"{len(texts)} plural forms: {source}")
        else:
            texts = [translation.text or ""]
        for text in texts:
            if not text.strip():
                problems.append(f"empty: {source}")
            elif _shape(text) != _shape(source):
                problems.append(f"placeholders differ: {source!r} -> {text!r}")
    assert problems == []


@pytest.mark.parametrize("code", TRANSLATED)
def test_qt_texts_are_translated(code: str) -> None:
    root = ET.parse(ROOT / "translations" / f"qt_{code}.ts").getroot()
    for message in root.iter("message"):
        source = message.findtext("source", "")
        text = message.findtext("translation", "")
        assert text.strip(), source
        assert _shape(text) == _shape(source), source
