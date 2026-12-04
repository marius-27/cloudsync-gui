"""Build the Arch package and exercise its staged installation.

Opt in on Arch with makepkg, the PKGBUILD's build dependencies and uv:
    CLOUDSYNC_TEST_ARCH=1 uv run pytest tests/integration/test_arch_package.py

The package is extracted into a temporary directory, never installed into the
host. Runtime libraries come from the test environment, not a clean Arch root.
"""

import os
import shutil
import signal
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from tests.integration.test_application_termination import (
    World,
    finish,
    run_until_synchronizing,
    world,
)

__all__ = ["world"]
ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    os.environ.get("CLOUDSYNC_TEST_ARCH") != "1",
    reason="builds an Arch package; set CLOUDSYNC_TEST_ARCH=1",
)


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    work = tmp_path_factory.mktemp("arch-package")
    for executable in ("uv", "makepkg", "bsdtar"):
        if shutil.which(executable) is None:
            pytest.fail(f"{executable} is required for the Arch package test")
    shutil.copy2(ROOT / "packaging/arch/PKGBUILD", work)
    subprocess.run(
        ["uv", "build", "--sdist", "--no-sources", "--out-dir", str(work), str(ROOT)],
        check=True,
        capture_output=True,
        timeout=120,
    )
    subprocess.run(
        ["makepkg", "--nodeps", "--cleanbuild"],
        cwd=work,
        check=True,
        capture_output=True,
        timeout=300,
    )
    package = next(work.glob("*.pkg.tar.zst"))
    destination = work / "installed"
    destination.mkdir()
    subprocess.run(
        ["bsdtar", "-xf", str(package), "-C", str(destination)],
        check=True,
        capture_output=True,
        timeout=60,
    )
    yield destination


def test_package_installs_programs_metadata_and_assets(installed: Path) -> None:
    site = (
        installed
        / "usr/lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages"
    )
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    info = (installed / ".PKGINFO").read_text()
    assert f"pkgver = {project['project']['version']}-1" in info
    for dep in (
        "python-keyring",
        "python-pynacl",
        "pyside6",
        "qt6-svg",
        "python-tomli-w",
        "python-watchdog",
    ):
        assert f"depend = {dep}" in info
    for name in ("cloudsync-gui", "cloudsync-gui-check-dependencies"):
        launcher = installed / "usr/bin" / name
        assert launcher.is_file()
        assert launcher.read_text().startswith("#!/usr/bin/python\n")
    assert (site / "cloudsync_gui/main.py").is_file()
    assert (site / "cloudsync_gui/assets/cloudsync-gui.svg").is_file()
    assert (site / "cloudsync_gui/assets/translations/cloudsync_gui_ro.qm").is_file()
    assert (installed / "usr/share/applications/cloudsync-gui.desktop").is_file()
    assert (
        installed / "usr/share/metainfo/io.github.marius_27.cloudsync_gui.metainfo.xml"
    ).is_file()


def test_packaged_icon_can_be_rendered(installed: Path, qapp: QApplication) -> None:
    site = (
        installed
        / "usr/lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages"
    )
    icon = QIcon(str(site / "cloudsync_gui/assets/cloudsync-gui.svg"))
    assert not icon.pixmap(32, 32).isNull()


def test_installed_application_synchronizes_and_stops_cleanly(
    installed: Path, world: World, tmp_path: Path
) -> None:
    site = (
        installed
        / "usr/lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages"
    )
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import cloudsync_gui; "
        "assert cloudsync_gui.__file__.startswith(sys.argv[1]); "
        "from cloudsync_gui.main import main; raise SystemExit(main())"
    )
    process = run_until_synchronizing(
        world, command=[sys.executable, "-I", "-c", code, str(site)], cwd=tmp_path
    )
    process.send_signal(signal.SIGTERM)
    exit_code, output = finish(process)
    assert exit_code == 0, output
    assert "SIGTERM received: quitting" in output
    assert world.client_events() == ["monitor", f"signal {signal.SIGTERM}"]


def test_removing_package_preserves_user_data(installed: Path, tmp_path: Path) -> None:
    """Use pacman on a disposable root, not on the host's package database."""
    for executable in ("pacman", "fakeroot"):
        if shutil.which(executable) is None:
            pytest.fail(f"{executable} is required for the Arch uninstall test")
    root = tmp_path / "root"
    root.mkdir()
    db = root / "var/lib/pacman"
    cache = root / "var/cache/pacman/pkg"
    hooks = root / "etc/pacman.d/hooks"
    for directory in (db, cache, hooks):
        directory.mkdir(parents=True)
    config = tmp_path / "pacman.conf"
    config.write_text("[options]\nArchitecture = x86_64\nSigLevel = Never\n")
    data = {
        "home/test/.config/cloudsync-gui/accounts.toml": b"account configuration",
        "home/test/.config/cloudsync-gui/onedrive/account/config": b"account token",
        "home/test/.local/share/cloudsync-gui/backups/kept.txt": b"backup",
        "home/test/.local/state/cloudsync-gui/activity.db": b"activity",
        "home/test/Cloud/file.txt": b"synchronized data",
        "home/test/.config/autostart/cloudsync-gui-managed.desktop": b"autostart",
        (
            "home/test/.local/share/applications/cloudsync-gui-managed.desktop"
        ): b"launcher",
    }
    for relative, content in data.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    package = next(installed.parent.glob("*.pkg.tar.zst"))
    assert not (installed / ".INSTALL").exists()
    assert not (installed / "usr/share/libalpm/hooks").exists()
    common = [
        "fakeroot",
        "pacman",
        "--root",
        str(root),
        "--dbpath",
        str(db),
        "--cachedir",
        str(cache),
        "--hookdir",
        str(hooks),
        "--logfile",
        str(root / "pacman.log"),
        "--config",
        str(config),
        "--noconfirm",
        "--noscriptlet",
    ]
    subprocess.run(
        [*common, "--upgrade", "--nodeps", "--nodeps", str(package)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert (root / "usr/bin/cloudsync-gui").is_file()
    subprocess.run(
        [*common, "--remove", "cloudsync-gui"],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert not (root / "usr/bin/cloudsync-gui").exists()
    assert not (root / "usr/share/applications/cloudsync-gui.desktop").exists()
    assert not (
        root
        / "usr/lib"
        / f"python{sys.version_info.major}.{sys.version_info.minor}"
        / "site-packages/cloudsync_gui"
    ).exists()
    assert not (
        root / "usr/share/icons/hicolor/scalable/apps/cloudsync-gui.svg"
    ).exists()
    for relative, content in data.items():
        assert (root / relative).read_bytes() == content
