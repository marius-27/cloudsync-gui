"""Per-user launcher registration preserves unrelated files."""

import shutil
import subprocess
from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.desktop_entry import register_desktop_entry


def test_registers_valid_launcher_and_icon_idempotently(tmp_path: Path) -> None:
    launcher = register_desktop_entry(data_home=tmp_path, executable="/tmp/python env")
    icon = tmp_path / "icons/hicolor/scalable/apps/cloudsync-gui-managed.svg"
    assert launcher == tmp_path / "applications/cloudsync-gui.desktop"
    assert icon.is_file()
    assert "Icon=cloudsync-gui-managed" in launcher.read_text()
    assert 'Exec="/tmp/python env" -m cloudsync_gui.main' in launcher.read_text()
    validator = shutil.which("desktop-file-validate")
    if validator:
        subprocess.run([validator, str(launcher)], check=True, capture_output=True)
    assert (
        register_desktop_entry(data_home=tmp_path, executable="/tmp/python env")
        == launcher
    )


@pytest.mark.parametrize("target", ["launcher", "icon"])
def test_rejects_unmanaged_destinations(tmp_path: Path, target: str) -> None:
    launcher = tmp_path / "applications/cloudsync-gui.desktop"
    icon = tmp_path / "icons/hicolor/scalable/apps/cloudsync-gui-managed.svg"
    destination = launcher if target == "launcher" else icon
    destination.parent.mkdir(parents=True)
    destination.write_text("user data")
    with pytest.raises(OSError):
        register_desktop_entry(data_home=tmp_path, executable="/usr/bin/python")
    assert destination.read_text() == "user data"
    assert not (icon if target == "launcher" else launcher).exists()
