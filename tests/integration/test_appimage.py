"""The application as the AppImage runs it.

Built with ``scripts/build_appimage.py`` (its folder, or the packed file),
the application starts with the Python inside, away from the project and
any virtual environment, finds the OneDrive client on the PATH, synchronizes
an account and, asked by the system to end, stops it cleanly (as in
test_application_termination).

Building takes a few seconds but copies about 400 MB, so it is not part of
the everyday suite::

    CLOUDSYNC_TEST_APPIMAGE=1 uv run pytest tests/integration/test_appimage.py

``CLOUDSYNC_TEST_APPIMAGE=/path/to/CloudSync_GUI-*.AppImage`` also runs the
packed file.
"""

import os
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.integration.test_application_termination import (
    World,
    finish,
    run_until_synchronizing,
    world,
)

__all__ = ["world"]  # the fixture, used below

ROOT = Path(__file__).resolve().parents[2]
REQUESTED = os.environ.get("CLOUDSYNC_TEST_APPIMAGE", "")

pytestmark = pytest.mark.skipif(
    not REQUESTED, reason="builds the AppImage; set CLOUDSYNC_TEST_APPIMAGE=1"
)


@pytest.fixture(scope="module")
def appdir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    out = tmp_path_factory.mktemp("appimage")
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "build_appimage.py"),
            "--appdir-only",
            "--out",
            str(out),
        ],
        check=True,
        capture_output=True,
        timeout=600,
    )
    yield out / "AppDir"


def isolated(world: World, outside: Path) -> World:
    """The application must not lean on this project: no virtual
    environment, no PYTHONPATH, started from an unrelated folder."""
    environment = {
        key: value
        for key, value in world.environment.items()
        if key not in {"VIRTUAL_ENV", "PYTHONHOME", "PYTHONSAFEPATH"}
    }
    # A decoy: a package of the same name on PYTHONPATH must be ignored (-I).
    decoy = outside / "decoy" / "cloudsync_gui"
    decoy.mkdir(parents=True)
    (decoy / "__init__.py").write_text("raise SystemExit('the decoy was imported')")
    (decoy / "main.py").write_text("raise SystemExit('the decoy was imported')")
    environment["PYTHONPATH"] = str(decoy.parent)
    return World(environment, world.events)


def ends_cleanly_on_sigterm(command: list[str], world: World, cwd: Path) -> None:
    application = run_until_synchronizing(world, command=command, cwd=cwd)

    application.send_signal(signal.SIGTERM)
    code, output = finish(application)

    assert code == 0, output
    assert "SIGTERM received: quitting" in output
    assert "Traceback" not in output
    assert world.client_events() == ["monitor", f"signal {signal.SIGTERM}"]


def test_the_appdir_runs_the_application(
    appdir: Path, world: World, tmp_path: Path
) -> None:
    ends_cleanly_on_sigterm(
        [str(appdir / "AppRun")], isolated(world, tmp_path), cwd=tmp_path
    )


def test_the_appdir_holds_the_application_and_nothing_for_development(
    appdir: Path,
) -> None:
    python = appdir / "usr" / "python" / "bin" / "python3.14"
    listing = subprocess.run(
        [
            str(python),
            "-I",
            "-c",
            "from importlib.metadata import distributions\n"
            "for d in distributions():\n"
            "    print(d.metadata['Name'].lower().replace('_', '-'))",
        ],
        check=True,
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin"},
    ).stdout.split()

    assert "cloudsync-gui" in listing
    assert "pyside6-essentials" in listing
    assert not {"pytest", "pytest-qt", "mypy", "ruff", "coverage"} & set(listing)
    assert not list(appdir.rglob("EXTERNALLY-MANAGED"))
    assert [
        p for p in appdir.rglob("*") if p.is_symlink() and p.readlink().is_absolute()
    ] == []


@pytest.mark.skipif(
    not REQUESTED.endswith(".AppImage"), reason="no packed AppImage given"
)
def test_the_appimage_runs_the_application(world: World, tmp_path: Path) -> None:
    appimage = Path(REQUESTED).resolve()
    assert appimage.is_file(), appimage

    ends_cleanly_on_sigterm([str(appimage)], isolated(world, tmp_path), cwd=tmp_path)
