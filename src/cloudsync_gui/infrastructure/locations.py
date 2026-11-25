"""Where private data lives on this computer, so it is never synchronized."""

import os
from collections.abc import Iterable
from pathlib import Path

from cloudsync_gui.domain.models import paths_overlap


def _xdg_dir(variable: str, fallback: Path) -> Path:
    value = os.environ.get(variable, "")
    return Path(value) if value and Path(value).is_absolute() else fallback


def private_data_roots() -> tuple[Path, ...]:
    """The XDG base directories for configuration, state, cache and data.

    They hold this application's sign-in tokens, but also those of the
    user's own OneDrive and rclone set-ups and the desktop's keyrings. A
    sync folder inside one of them, or containing one (such as the home
    folder itself), would upload all of that to the cloud.
    """
    home = Path.home()
    return (
        _xdg_dir("XDG_CONFIG_HOME", home / ".config"),
        _xdg_dir("XDG_STATE_HOME", home / ".local" / "state"),
        _xdg_dir("XDG_CACHE_HOME", home / ".cache"),
        _xdg_dir("XDG_DATA_HOME", home / ".local" / "share"),
    )


def touches_private_data(folder: Path, protected: Iterable[Path]) -> bool:
    """Whether ``folder`` is, contains or lies inside a protected directory.

    Symbolic links are resolved first, so a link to ``~/.config`` placed
    somewhere else is caught as well.
    """
    real_folder = folder.resolve()
    return any(paths_overlap(real_folder, root.resolve()) for root in protected)
