"""Launchers the application writes start it again, from an AppImage too.

An AppImage mounts its contents under /tmp only while it runs; a launcher
pointing at the interpreter inside would be broken the moment the
application quits. Run from an AppImage, the launchers start the AppImage.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.autostart import Autostart, launch_command
from cloudsync_gui.infrastructure.desktop_entry import register_desktop_entry

MOUNT = "/tmp/.mount_CloudSabc123"
INSIDE = f"{MOUNT}/usr/python/bin/python3.14"
APPIMAGE = "/home/user/Applications/CloudSync GUI-x86_64.AppImage"
FROM_APPIMAGE = {"APPIMAGE": APPIMAGE, "APPDIR": MOUNT}


def exec_line(content: str) -> str:
    return next(line for line in content.splitlines() if line.startswith("Exec="))


def test_installed_normally_the_interpreter_runs_the_module() -> None:
    assert (
        launch_command("/usr/bin/python3", environ={})
        == '"/usr/bin/python3" -m cloudsync_gui.main'
    )


def test_from_an_appimage_the_appimage_itself_is_started() -> None:
    assert launch_command(INSIDE, environ=FROM_APPIMAGE) == f'"{APPIMAGE}"'


@pytest.mark.parametrize(
    "environ",
    [
        # Inherited by a program the AppImage started, which is not inside it.
        {"APPIMAGE": APPIMAGE, "APPDIR": "/tmp/.mount_Other999"},
        {"APPIMAGE": APPIMAGE},
        {"APPDIR": MOUNT},
        {"APPIMAGE": "CloudSync.AppImage", "APPDIR": MOUNT},
        {"APPIMAGE": APPIMAGE, "APPDIR": "tmp/.mount_CloudSabc123"},
        {"APPIMAGE": "", "APPDIR": MOUNT},
    ],
    ids=[
        "other-mount",
        "no-appdir",
        "no-appimage",
        "relative",
        "relative-dir",
        "empty",
    ],
)
def test_appimage_variables_are_trusted_only_from_inside_it(
    environ: dict[str, str],
) -> None:
    assert launch_command(INSIDE, environ=environ).endswith(" -m cloudsync_gui.main")


def test_a_mount_folder_sharing_a_prefix_is_not_inside() -> None:
    environ = {"APPIMAGE": APPIMAGE, "APPDIR": "/tmp/.mount_CloudSabc"}

    assert launch_command(INSIDE, environ=environ).endswith(" -m cloudsync_gui.main")


def test_autostart_from_an_appimage_starts_the_appimage(tmp_path: Path) -> None:
    entry = tmp_path / "autostart" / "cloudsync-gui-managed.desktop"

    Autostart(entry, executable=INSIDE, environ=FROM_APPIMAGE).set_enabled(True)

    content = entry.read_text()
    assert exec_line(content) == f'Exec="{APPIMAGE}"'
    assert MOUNT not in content
    validator = shutil.which("desktop-file-validate")
    if validator:
        subprocess.run([validator, str(entry)], check=True, capture_output=True)


def test_registered_launcher_from_an_appimage_starts_the_appimage(
    tmp_path: Path,
) -> None:
    launcher = register_desktop_entry(
        data_home=tmp_path, executable=INSIDE, environ=FROM_APPIMAGE
    )

    content = launcher.read_text()
    assert exec_line(content) == f'Exec="{APPIMAGE}"'
    assert MOUNT not in content
    validator = shutil.which("desktop-file-validate")
    if validator:
        subprocess.run([validator, str(launcher)], check=True, capture_output=True)


def test_an_appimage_path_is_quoted_like_any_other() -> None:
    environ = {"APPIMAGE": '/home/u/Apps/Cloud$Sync "100%".AppImage', "APPDIR": MOUNT}

    assert (
        launch_command(INSIDE, environ=environ)
        == '"/home/u/Apps/Cloud\\\\$Sync \\\\"100%%\\\\".AppImage"'
    )


def test_a_relative_mount_folder_is_never_trusted() -> None:
    """Even when the interpreter's own path is relative and inside it."""
    environ = {"APPIMAGE": APPIMAGE, "APPDIR": "usr"}

    assert launch_command("usr/python/bin/python3.14", environ=environ).endswith(
        " -m cloudsync_gui.main"
    )
