"""Keeping the application's files private to the user who runs it.

Everything the application stores (account list, engine configurations,
tokens, sync state, caches) lives in directories only the user can enter
(0700); files are readable only by the user (0600). A private directory is
what really protects its content: nobody else can even reach the files in
it, whatever their own mode. Files are tightened as well, in depth.
"""

import os
import stat
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path

PRIVATE_DIRECTORY_MODE = 0o700
PRIVATE_FILE_MODE = 0o600
_GROUP_AND_OTHERS = 0o077


class InsecureLocationError(OSError):
    """A location cannot be made private: it is a symbolic link, not a
    directory, or it belongs to another user."""


def _check_owned_directory(path: Path) -> os.stat_result:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode):
        raise InsecureLocationError(
            f"{path} is a symbolic link; refusing to keep private data there"
        )
    if not stat.S_ISDIR(info.st_mode):
        raise InsecureLocationError(f"{path} is not a directory")
    if info.st_uid != os.getuid():
        raise InsecureLocationError(f"{path} belongs to another user")
    return info


def make_private_directory(path: Path, *, private_from: Path) -> None:
    """Create ``path`` if needed and make it and its parents up to
    ``private_from`` (included) accessible only to the user.

    Every directory that has to be created, at any level, is created 0700:
    ``Path.mkdir(parents=True)`` would give intermediate ones the default
    0755 and let anyone list them. Existing directories above
    ``private_from`` (such as ``~/.config``) are not changed.

    Raises:
        ValueError: ``path`` is not inside ``private_from``.
        InsecureLocationError: A directory in that range is a symbolic
            link, a file, or another user's.
    """
    if not path.is_absolute() or not path.is_relative_to(private_from):
        raise ValueError(f"{path} must be an absolute path inside {private_from}")
    for directory in reversed([path, *path.parents]):
        if not os.path.lexists(directory):
            # Created meanwhile by someone else: checked below like any other.
            with suppress(FileExistsError):
                directory.mkdir(mode=PRIVATE_DIRECTORY_MODE)
            directory.chmod(PRIVATE_DIRECTORY_MODE)
    for directory in [path, *path.parents]:
        info = _check_owned_directory(directory)
        if stat.S_IMODE(info.st_mode) != PRIVATE_DIRECTORY_MODE:
            directory.chmod(PRIVATE_DIRECTORY_MODE)
        if directory == private_from:
            break


def write_private_file(path: Path, content: str) -> None:
    """Replace ``path`` atomically with ``content``, readable only by the user.

    The text goes to a new temporary file first (never an existing one,
    never through a symbolic link), is flushed to disk, then renamed over
    ``path``: a reader sees either the old or the new file, never half of
    one, and a crash cannot leave a truncated configuration behind.
    """
    write_private_bytes(path, content.encode("utf-8"))


def write_private_bytes(path: Path, content: bytes) -> None:
    """:func:`write_private_file` for content that may not be text."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.unlink(missing_ok=True)  # Left by a crash; may have any mode.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
    descriptor = os.open(temporary, flags, PRIVATE_FILE_MODE)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def enforce_private_tree(root: Path) -> list[Path]:
    """Remove group and others' permissions from everything under ``root``.

    Engines create files (caches, databases, logs) with the system's default
    mode; this repairs them, and anything left from older versions. Symbolic
    links are neither followed nor changed. Returns what was tightened.

    Raises:
        InsecureLocationError: ``root`` is unsafe, or something inside it
            belongs to another user (nothing is changed in that case).
    """
    if not os.path.lexists(root):
        return []
    _check_owned_directory(root)
    entries: list[tuple[Path, os.stat_result]] = [(root, root.lstat())]
    for directory, subdirectories, files in os.walk(root, followlinks=False):
        for name in (*subdirectories, *files):
            path = Path(directory) / name
            entries.append((path, path.lstat()))

    foreign = [path for path, info in entries if info.st_uid != os.getuid()]
    if foreign:
        raise InsecureLocationError(
            f"{len(foreign)} item(s) under {root} belong to another user, "
            f"e.g. {foreign[0]}"
        )

    tightened: list[Path] = []
    for path, info in entries:
        if stat.S_ISLNK(info.st_mode):
            continue
        mode = stat.S_IMODE(info.st_mode)
        if mode & _GROUP_AND_OTHERS:
            path.chmod(mode & ~_GROUP_AND_OTHERS)
            tightened.append(path)
    return tightened


def enforce_private_trees(roots: Iterable[Path]) -> list[Path]:
    """:func:`enforce_private_tree` for several roots."""
    return [path for root in roots for path in enforce_private_tree(root)]
