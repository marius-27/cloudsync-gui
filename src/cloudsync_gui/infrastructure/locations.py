"""Where private data lives on this computer, so it is never synchronized."""

import os
import re
import shutil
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


APPLICATION_DIRECTORY_NAME = "cloudsync-gui"


def application_directories() -> tuple[Path, ...]:
    """Where this application keeps its own data: configuration (accounts,
    engine configurations, tokens), state (sync state) and cache."""
    home = Path.home()
    return tuple(
        base / APPLICATION_DIRECTORY_NAME
        for base in (
            _xdg_dir("XDG_CONFIG_HOME", home / ".config"),
            _xdg_dir("XDG_STATE_HOME", home / ".local" / "state"),
            _xdg_dir("XDG_CACHE_HOME", home / ".cache"),
        )
    )


def touches_private_data(folder: Path, protected: Iterable[Path]) -> bool:
    """Whether ``folder`` is, contains or lies inside a protected directory.

    Symbolic links are resolved first, so a link to ``~/.config`` placed
    somewhere else is caught as well.
    """
    real_folder = folder.resolve()
    return any(paths_overlap(real_folder, root.resolve()) for root in protected)


def folders_overlap(first: Path, second: Path) -> bool:
    """Whether two folders share files, once symbolic links are resolved.

    ``~/Drive`` and a link to it count as the same folder.
    """
    return paths_overlap(first.resolve(), second.resolve())


_SAFE_ACCOUNT_ID = re.compile(r"[A-Za-z0-9_-]+")


def remove_account_directory(root: Path, account_id: str) -> None:
    """Delete ``root/account_id`` and everything in it, and nothing else.

    Only an id made of letters, digits, ``-`` and ``_`` is accepted, so the
    target is always a direct child of ``root``. If that entry is a
    symbolic link, only the link is removed, never what it points to (for
    example a sync folder); links inside the directory are removed the same
    way, as ``shutil.rmtree`` does not follow them. A missing directory is
    not an error, so a removal interrupted half-way can simply be repeated.

    Raises:
        ValueError: The id or the root is unsafe.
        OSError: Something could not be deleted.
    """
    if not _SAFE_ACCOUNT_ID.fullmatch(account_id):
        raise ValueError("Account id may only contain letters, digits, '-' and '_'")
    if not root.is_absolute() or root == Path(root.anchor):
        raise ValueError(f"Refusing to remove data under {root}")
    target = root / account_id
    if target.is_symlink() or target.is_file():
        target.unlink()
    elif target.is_dir():
        shutil.rmtree(target)
