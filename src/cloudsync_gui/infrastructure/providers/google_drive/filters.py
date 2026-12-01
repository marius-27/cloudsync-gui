"""An account's selection (D26) as rclone filter rules (D29).

Checked with rclone v1.76.0: rules are read in order and the first match
decides. ``/A/**`` is anchored at the synchronized root and matches
everything under ``A``; names are globs, so ``\\ * ? [ ] { }`` are escaped
with a backslash (folders such as ``Photos [2023]`` or ``a*b`` then match
only themselves).

Two-way runs keep the check file in both folders (``--check-access``), so it
is always included first. Folders left out are ignored on both sides: bisync
neither copies nor deletes anything in them.
"""

import hashlib
from pathlib import PurePosixPath

from cloudsync_gui.domain.models import SelectionMode, SelectiveSync
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    ACCESS_CHECK_FILE,
)

_GLOB_SPECIALS = frozenset("\\*?[]{}")

HEADER = (
    "# Written by CloudSync GUI from the folders chosen for this account.\n"
    "# Changes made here will be overwritten.\n"
)


def escape_glob(text: str) -> str:
    """``text`` matching only itself in an rclone filter rule."""
    return "".join(f"\\{c}" if c in _GLOB_SPECIALS else c for c in text)


def _folder(path: PurePosixPath) -> str:
    return "/" + "/".join(escape_glob(name) for name in path.parts) + "/**"


def rclone_filters(selection: SelectiveSync) -> str | None:
    """The filter file for ``selection``; None when everything is synchronized
    (then no filter is passed at all, as before selections existed)."""
    if selection.is_everything:
        return None
    lines = [f"+ /{escape_glob(ACCESS_CHECK_FILE)}"]
    lines += [f"- {_folder(path)}" for path in selection.excluded]
    if selection.mode is SelectionMode.ONLY:
        lines += [f"+ {_folder(path)}" for path in selection.included]
        lines.append("- **")
    return HEADER + "\n".join(lines) + "\n"


def filter_rules(selection: SelectiveSync) -> tuple[str, ...]:
    """The rules of :func:`rclone_filters`, one per ``--filter`` option."""
    text = rclone_filters(selection)
    if text is None:
        return ()
    return tuple(
        line for line in text.splitlines() if line and not line.startswith("#")
    )


def filters_signature(filters: str | None) -> str | None:
    """Identifies the rules a reconciliation was made with."""
    if filters is None:
        return None
    return hashlib.sha256(filters.encode()).hexdigest()
