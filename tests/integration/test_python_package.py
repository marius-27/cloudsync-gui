"""The Python package, as packaging tools receive it.

The wheel and the source archive are built once, by the project's own build
backend, and checked for what an installed application needs: every module,
the icon and the compiled translations, the launch command and the license.
The launcher and AppStream files in ``packaging/linux`` are checked against
the package and against the launcher the application writes for itself, and
with the desktop's own validators when they are installed.
"""

import configparser
import shutil
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from email.parser import HeaderParser
from pathlib import Path
from xml.etree import ElementTree

import pytest

from cloudsync_gui.infrastructure.desktop_entry import register_desktop_entry
from cloudsync_gui.presentation.application import APP_ID

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ROOT / "src" / "cloudsync_gui"
LINUX = ROOT / "packaging" / "linux"
DESKTOP_FILE = LINUX / "cloudsync-gui.desktop"
METAINFO = LINUX / "io.github.marius_27.cloudsync_gui.metainfo.xml"
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
NAME, VERSION = "cloudsync_gui", PROJECT["project"]["version"]

UV = shutil.which("uv")


@dataclass(frozen=True)
class Built:
    wheel: Path
    sdist: Path

    def wheel_files(self) -> set[str]:
        with zipfile.ZipFile(self.wheel) as archive:
            return set(archive.namelist())

    def wheel_text(self, name: str) -> str:
        with zipfile.ZipFile(self.wheel) as archive:
            return archive.read(name).decode("utf-8")

    def sdist_files(self) -> set[str]:
        with tarfile.open(self.sdist) as archive:
            return {member.name for member in archive.getmembers()}


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Built]:
    if UV is None:
        pytest.skip("uv not installed")
    out = tmp_path_factory.mktemp("dist")
    subprocess.run(
        [UV, "build", "--no-sources", "--out-dir", str(out), str(ROOT)],
        check=True,
        capture_output=True,
        timeout=120,
    )
    yield Built(
        wheel=out / f"{NAME}-{VERSION}-py3-none-any.whl",
        sdist=out / f"{NAME}-{VERSION}.tar.gz",
    )


def desktop_entry(path: Path) -> configparser.SectionProxy:
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str  # type: ignore[assignment,method-assign]
    parser.read(path, encoding="utf-8")
    return parser["Desktop Entry"]


# --- the wheel --------------------------------------------------------------------


def test_the_wheel_holds_every_module(built: Built) -> None:
    expected = {
        f"{NAME}/{path.relative_to(SOURCES).as_posix()}"
        for path in SOURCES.rglob("*.py")
    }
    packaged = {name for name in built.wheel_files() if name.endswith(".py")}

    assert packaged == expected


def test_the_wheel_holds_the_icon_and_every_translation(built: Built) -> None:
    assets = {
        f"{NAME}/{path.relative_to(SOURCES).as_posix()}"
        for path in (SOURCES / "assets").rglob("*")
        if path.is_file()
    }
    assert f"{NAME}/assets/cloudsync-gui.svg" in assets
    translations = {"cloudsync_gui_en", "cloudsync_gui_ro", "qt_ro"}
    assert {f"{NAME}/assets/translations/{n}.qm" for n in translations} < assets

    assert assets <= built.wheel_files()


def test_the_wheel_holds_nothing_else(built: Built) -> None:
    """No tests, caches or development files reach the users."""
    unexpected = {
        name
        for name in built.wheel_files()
        if not name.startswith((f"{NAME}/", f"{NAME}-{VERSION}.dist-info/"))
        or "__pycache__" in name
        or name.endswith((".pyc", ".ts", ".orig"))
    }

    assert unexpected == set()


def test_the_wheel_installs_the_launch_command(built: Built) -> None:
    entry_points = configparser.ConfigParser()
    entry_points.read_string(
        built.wheel_text(f"{NAME}-{VERSION}.dist-info/entry_points.txt")
    )

    assert dict(entry_points["console_scripts"]) == {
        "cloudsync-gui": "cloudsync_gui.main:main",
        "cloudsync-gui-check-dependencies": "cloudsync_gui.dependency_check:main",
    }


def test_the_wheel_carries_the_license(built: Built) -> None:
    info = f"{NAME}-{VERSION}.dist-info"
    metadata = HeaderParser().parsestr(built.wheel_text(f"{info}/METADATA"))

    assert metadata["License-Expression"] == "GPL-3.0-or-later"
    assert built.wheel_text(f"{info}/licenses/LICENSE") == (ROOT / "LICENSE").read_text(
        encoding="utf-8"
    )
    assert metadata["Requires-Python"] == ">=3.14"


def test_the_installed_package_finds_its_files(built: Built, tmp_path: Path) -> None:
    """Installed from the wheel alone, away from the source tree, the
    package reads its icon and translations as the application does."""
    assert UV is not None
    target = tmp_path / "site"
    subprocess.run(
        [UV, "pip", "install", "--no-deps", "--target", str(target), str(built.wheel)],
        check=True,
        capture_output=True,
        timeout=120,
    )
    probe = (
        "import sys; sys.path.insert(0, sys.argv[1])\n"
        "from importlib.resources import files\n"
        "from importlib.metadata import version\n"
        "import cloudsync_gui\n"
        "assets = files('cloudsync_gui').joinpath('assets')\n"
        "print(cloudsync_gui.__file__)\n"
        "print(len(assets.joinpath('cloudsync-gui.svg').read_bytes()))\n"
        "romanian = assets.joinpath('translations', 'cloudsync_gui_ro.qm')\n"
        "print(len(romanian.read_bytes()))\n"
        "print(version('cloudsync-gui'))\n"
    )

    result = subprocess.run(
        [sys.executable, "-I", "-c", probe, str(target)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
        cwd=tmp_path,
    )

    location, icon, translation, version = result.stdout.split()
    assert Path(location).is_relative_to(target)
    assert int(icon) > 0
    assert int(translation) > 0
    assert version == VERSION


# --- the source archive -----------------------------------------------------------


def test_the_source_archive_can_build_a_distribution_package(built: Built) -> None:
    top = f"{NAME}-{VERSION}"

    assert {
        f"{top}/LICENSE",
        f"{top}/pyproject.toml",
        f"{top}/packaging/linux/{DESKTOP_FILE.name}",
        f"{top}/packaging/linux/{METAINFO.name}",
        f"{top}/src/{NAME}/assets/cloudsync-gui.svg",
    } <= built.sdist_files()


# --- launcher and AppStream metadata ---------------------------------------------


def test_the_launcher_starts_the_installed_command() -> None:
    entry = desktop_entry(DESKTOP_FILE)

    assert entry["Exec"] in PROJECT["project"]["scripts"]
    assert entry["Icon"] == "cloudsync-gui"
    # Wayland matches windows to their launcher by this name.
    assert entry["StartupWMClass"] == APP_ID
    assert DESKTOP_FILE.stem == APP_ID


def test_the_launcher_matches_the_one_the_application_writes(tmp_path: Path) -> None:
    """Menu > Register application writes its own launcher; both describe the
    application the same way."""
    written = desktop_entry(register_desktop_entry(data_home=tmp_path))
    packaged = desktop_entry(DESKTOP_FILE)

    for key in ("Type", "Name", "Comment", "Categories", "StartupWMClass", "Terminal"):
        assert packaged[key] == written[key], key


def test_the_appstream_metadata_matches_the_package() -> None:
    component = ElementTree.parse(METAINFO).getroot()

    assert component.findtext("id") == METAINFO.name.removesuffix(".metainfo.xml")
    assert component.findtext("project_license") == PROJECT["project"]["license"]
    assert component.findtext("launchable[@type='desktop-id']") == DESKTOP_FILE.name
    assert component.findtext("provides/binary") == desktop_entry(DESKTOP_FILE)["Exec"]
    assert component.findtext("name") == desktop_entry(DESKTOP_FILE)["Name"]
    assert {c.text for c in component.iterfind("categories/category")} == set(
        desktop_entry(DESKTOP_FILE)["Categories"].strip(";").split(";")
    )


@pytest.mark.skipif(
    shutil.which("desktop-file-validate") is None,
    reason="desktop-file-validate not installed",
)
def test_the_launcher_is_valid() -> None:
    result = subprocess.run(
        ["desktop-file-validate", str(DESKTOP_FILE)],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout == "", result.stdout  # no hints or warnings either


@pytest.mark.skipif(
    shutil.which("appstreamcli") is None, reason="appstreamcli not installed"
)
def test_the_appstream_metadata_is_valid() -> None:
    result = subprocess.run(
        ["appstreamcli", "validate", "--pedantic", "--no-net", str(METAINFO)],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Validation was successful." in result.stdout, result.stdout
