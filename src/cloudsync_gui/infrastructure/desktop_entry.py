"""Register a user-owned XDG desktop launcher and application icon."""

import os
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from importlib.resources import files
from pathlib import Path

from cloudsync_gui.infrastructure.autostart import launch_command

_DESKTOP_MARKER = "X-CloudSync-Managed=true"
_ICON_MARKER = "<!-- CloudSync GUI managed icon -->"


def _data_home() -> Path:
    value = os.environ.get("XDG_DATA_HOME", "")
    return (
        Path(value)
        if value and Path(value).is_absolute()
        else Path.home() / ".local/share"
    )


def _check_destination(path: Path, marker: str) -> None:
    if path.is_symlink():
        raise OSError(f"Refusing symbolic link: {path}")
    try:
        content = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return
    if marker not in content:
        raise OSError(f"File is not managed by CloudSync GUI: {path}")


def _write_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as file:
            temporary = file.name
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            with suppress(FileNotFoundError):
                os.unlink(temporary)


def register_desktop_entry(
    *,
    data_home: Path | None = None,
    executable: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> Path:
    """Install the launcher and icon, returning the launcher path."""
    root = data_home or _data_home()
    desktop = root / "applications" / "cloudsync-gui.desktop"
    icon = (
        root / "icons" / "hicolor" / "scalable" / "apps" / "cloudsync-gui-managed.svg"
    )
    _check_destination(desktop, _DESKTOP_MARKER)
    _check_destination(icon, _ICON_MARKER)
    command = launch_command(executable, environ)
    svg = (
        files("cloudsync_gui")
        .joinpath("assets", "cloudsync-gui.svg")
        .read_text(encoding="utf-8")
    )
    launcher = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=CloudSync GUI\n"
        "Comment=Synchronize cloud accounts\n"
        f"Exec={command}\n"
        "Icon=cloudsync-gui-managed\n"
        "Terminal=false\n"
        "Categories=Network;FileTransfer;\n"
        "StartupWMClass=cloudsync-gui\n"
        f"{_DESKTOP_MARKER}\n"
    )
    _write_atomic(icon, svg)
    _write_atomic(desktop, launcher)
    return desktop
