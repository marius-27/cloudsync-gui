"""Refresh the translation catalogues from the source code (D34).

Usage, from the repository root::

    uv run python scripts/update_translations.py           # update the files
    uv run python scripts/update_translations.py --check   # only compare

``pyside6-lupdate`` collects every translatable text into
``translations/cloudsync_gui_<code>.ts``, keeping the translations already
made and dropping texts no longer in the code. ``pyside6-lrelease`` then
compiles each catalogue into ``src/cloudsync_gui/assets/translations``, where
the application loads it. Translations are edited in the ``.ts`` files, by
hand or with ``pyside6-linguist``; run this script again afterwards.

Qt's own texts (standard buttons, the wizard's buttons, the text fields'
menu) come from Qt's catalogues, but Qt has none for some languages, such as
Romanian. ``translations/qt_<code>.ts`` fills that gap: it is written by
hand, never refreshed from the code, and only compiled.

With ``--check`` nothing is written: the script exits with status 1 when a
catalogue or a compiled file is not up to date.
"""

import argparse
import filecmp
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = ROOT / "src" / "cloudsync_gui"
CATALOGUES = ROOT / "translations"
COMPILED = SOURCES / "assets" / "translations"
PREFIX = "cloudsync_gui"
QT_PREFIX = "qt"
LANGUAGES = ("en", "ro")
"""Language codes with a catalogue; the source texts are English."""


def _tool(name: str) -> str:
    """A Qt tool from the virtual environment running this script."""
    beside = Path(sys.executable).parent / name
    found = str(beside) if beside.exists() else shutil.which(name)
    if found is None:
        raise SystemExit(f"{name} not found; run `uv sync` first")
    return found


def _sources() -> list[str]:
    return sorted(str(path.relative_to(ROOT)) for path in SOURCES.rglob("*.py"))


def update(catalogues: Path, compiled: Path) -> None:
    """Write the ``.ts`` files into ``catalogues``, the ``.qm`` into ``compiled``."""
    catalogues.mkdir(parents=True, exist_ok=True)
    compiled.mkdir(parents=True, exist_ok=True)
    for code in LANGUAGES:
        catalogue = catalogues / f"{PREFIX}_{code}.ts"
        subprocess.run(
            [
                _tool("pyside6-lupdate"),
                *_sources(),
                "-no-obsolete",
                "-locations",
                "none",
                "-source-language",
                "en",
                "-target-language",
                code,
                "-ts",
                str(catalogue),
            ],
            cwd=ROOT,
            check=True,
            capture_output=True,
        )
        _compile(catalogue, compiled / f"{PREFIX}_{code}.qm")
        qt_catalogue = catalogues / f"{QT_PREFIX}_{code}.ts"
        if qt_catalogue.exists():
            _compile(qt_catalogue, compiled / f"{QT_PREFIX}_{code}.qm")


def _compile(catalogue: Path, target: Path) -> None:
    subprocess.run(
        [_tool("pyside6-lrelease"), str(catalogue), "-qm", str(target)],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )


def stale_files() -> list[str]:
    """Catalogues and compiled files that differ from a fresh update."""
    stale: list[str] = []
    with tempfile.TemporaryDirectory() as temporary:
        catalogues = Path(temporary) / "translations"
        compiled = Path(temporary) / "compiled"
        if CATALOGUES.exists():
            shutil.copytree(CATALOGUES, catalogues)
        update(catalogues, compiled)
        expected = [
            (catalogues / f"{PREFIX}_{code}.ts", CATALOGUES) for code in LANGUAGES
        ] + [(path, COMPILED) for path in sorted(compiled.iterdir())]
        for fresh, kept in expected:
            current = kept / fresh.name
            if not current.exists() or not filecmp.cmp(fresh, current, shallow=False):
                stale.append(str(current.relative_to(ROOT)))
        built = {path.name for path in compiled.iterdir()}
        if COMPILED.exists():
            stale.extend(
                str(path.relative_to(ROOT))
                for path in sorted(COMPILED.iterdir())
                if path.name not in built
            )
    return stale


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="only report out-of-date files"
    )
    if parser.parse_args().check:
        stale = stale_files()
        for path in stale:
            print(f"out of date: {path}")
        return 1 if stale else 0
    update(CATALOGUES, COMPILED)
    return 0


if __name__ == "__main__":
    sys.exit(main())
