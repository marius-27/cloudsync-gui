"""Manage this application's per-user XDG autostart entry."""

import os
import sys
import tempfile
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path

_FILE = "cloudsync-gui-managed.desktop"
_MARKER = "X-CloudSync-Managed=true"


def default_autostart_file() -> Path:
    value = os.environ.get("XDG_CONFIG_HOME", "")
    base = (
        Path(value) if value and Path(value).is_absolute() else Path.home() / ".config"
    )
    return base / "autostart" / _FILE


def _exec_arg(value: str) -> str:
    """Quote a desktop-entry argument, including its string-escape layer."""
    if not value or any(char in value for char in "\n\r\x00="):
        raise ValueError("The application executable has an unsupported path")
    value = value.replace("%", "%%").replace("\\", "\\\\\\\\")
    for char in ('"', "$", "`"):
        value = value.replace(char, "\\\\" + char)
    return f'"{value}"'


def launch_command(
    executable: str | None = None, environ: Mapping[str, str] | None = None
) -> str:
    """The ``Exec`` value of a launcher that starts this application again.

    Run from an AppImage, the interpreter lives in a folder the AppImage
    mounts for as long as it runs (``$APPDIR``, under /tmp), gone once the
    application quits: the launcher starts the AppImage itself (``$APPIMAGE``)
    instead. Both variables are set by the AppImage runtime; they are only
    trusted when the interpreter really is inside ``$APPDIR``.
    """
    executable = executable or sys.executable
    environ = os.environ if environ is None else environ
    appimage, appdir = environ.get("APPIMAGE", ""), environ.get("APPDIR", "")
    # Missing or empty, a variable is not an absolute path ("" is ".").
    if (
        Path(appimage).is_absolute()
        and Path(appdir).is_absolute()
        and Path(executable).is_relative_to(appdir)
    ):
        return _exec_arg(appimage)
    return f"{_exec_arg(executable)} -m cloudsync_gui.main"


class Autostart:
    """Manage only our own entry; never replace an unrelated file."""

    def __init__(
        self,
        path: Path | None = None,
        executable: str | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self._path = path or default_autostart_file()
        self._executable = executable
        self._environ = environ

    def is_enabled(self) -> bool:
        if self._path.is_symlink():
            raise OSError("Autostart entry is a symbolic link")
        try:
            lines = self._path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return False
        if _MARKER not in lines:
            raise OSError("The autostart entry is not managed by CloudSync GUI")
        return "Hidden=true" not in lines

    def set_enabled(self, enabled: bool) -> None:
        if os.path.lexists(self._path):
            self.is_enabled()  # Reject symlinks and unrelated files.
        if not enabled:
            self._path.unlink(missing_ok=True)
            return
        command = launch_command(self._executable, self._environ)
        content = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=CloudSync GUI\n"
            f"Exec={command}\n"
            "Terminal=false\n"
            f"{_MARKER}\n"
        )
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self._path.parent, delete=False
            ) as file:
                temporary = file.name
                file.write(content)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, self._path)
            temporary = None
        finally:
            if temporary is not None:
                with suppress(FileNotFoundError):
                    os.unlink(temporary)
