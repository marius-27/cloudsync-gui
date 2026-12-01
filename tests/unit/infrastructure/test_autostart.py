"""Per-user desktop autostart is explicit and preserves unrelated entries."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.autostart import Autostart, default_autostart_file


def test_enable_disable_and_desktop_entry_validation(tmp_path: Path) -> None:
    entry = tmp_path / "autostart" / "app.desktop"
    manager = Autostart(entry, executable='/opt/a b/python$"%')
    assert not manager.is_enabled()
    manager.set_enabled(True)
    assert manager.is_enabled()
    content = entry.read_text()
    assert "-m cloudsync_gui.main" in content
    assert "%%" in content
    validator = shutil.which("desktop-file-validate")
    if validator:
        subprocess.run([validator, str(entry)], check=True, capture_output=True)
    manager.set_enabled(False)
    assert not manager.is_enabled()
    assert not entry.exists()


def test_never_replace_foreign_file_or_follow_symlink(tmp_path: Path) -> None:
    entry = tmp_path / "app.desktop"
    entry.write_text("user settings")
    manager = Autostart(entry, executable="/usr/bin/python")
    with pytest.raises(OSError):
        manager.set_enabled(True)
    with pytest.raises(OSError):
        manager.set_enabled(False)
    assert entry.read_text() == "user settings"
    target = tmp_path / "target"
    target.write_text("untouched")
    link = tmp_path / "link.desktop"
    link.symlink_to(target)
    with pytest.raises(OSError):
        Autostart(link).set_enabled(True)
    assert target.read_text() == "untouched"


def test_xdg_path_and_invalid_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert (
        default_autostart_file()
        == tmp_path / "autostart" / "cloudsync-gui-managed.desktop"
    )
    entry = tmp_path / "entry.desktop"
    with pytest.raises(ValueError):
        Autostart(entry, executable="/bad\npath").set_enabled(True)
    assert not os.path.exists(entry)
