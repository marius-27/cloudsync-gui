"""Finds the sync engines' executables on the system (FR-02)."""

import os
from collections.abc import Iterator, Sequence
from pathlib import Path

DEFAULT_FALLBACK_DIRECTORIES: tuple[Path, ...] = (
    Path.home() / ".local" / "bin",
    Path("/usr/local/bin"),
    Path("/usr/bin"),
)
"""Searched after PATH.

An application started from the desktop menu or at login often gets a
shorter PATH than a terminal, without ``~/.local/bin`` for example.
"""


def find_executable(
    name: str,
    *,
    search_path: str | None = None,
    fallback_directories: Sequence[Path] = DEFAULT_FALLBACK_DIRECTORIES,
) -> Path | None:
    """Return the absolute path of the program ``name``, or None if missing.

    Directories are searched in PATH order, then ``fallback_directories``.
    Relative PATH entries, including an empty entry that would mean the
    current directory, are skipped: otherwise a file called ``onedrive`` in
    whatever folder the application was started from could be run instead
    of the real client.

    Args:
        name: A bare program name such as ``"rclone"``, without any slash.
        search_path: The PATH to search; defaults to the process's own PATH.
        fallback_directories: Extra directories searched after PATH.

    Raises:
        ValueError: ``name`` is empty or contains a path separator.
    """
    if not name or "/" in name or name in {".", ".."}:
        raise ValueError(f"Expected a bare program name, got {name!r}")

    for directory in _search_directories(search_path, fallback_directories):
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _search_directories(
    search_path: str | None, fallback_directories: Sequence[Path]
) -> Iterator[Path]:
    path = os.environ.get("PATH", "") if search_path is None else search_path
    seen: set[Path] = set()
    for entry in [*path.split(os.pathsep), *map(str, fallback_directories)]:
        directory = Path(entry)
        if not entry or not directory.is_absolute() or directory in seen:
            continue
        seen.add(directory)
        yield directory
