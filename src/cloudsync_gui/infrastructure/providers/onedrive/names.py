"""Local names the OneDrive client v2.5.12 would not upload (D31).

The rules are the client's own, read in its source: ``isValidName``,
``containsBadWhiteSpace``, ``containsASCIIHTMLCodes``,
``containsASCIIControlCodes`` (src/util.d), applied in that order by
``checkPathAgainstMicrosoftNamingRestrictions``, after an encoding check
and a path length check in ``scanPathForNewData`` (src/sync.d). The client
skips such an item with a message and keeps it on this computer only; a
folder is skipped with everything inside it.

OneDrive ignores letter case: the client refuses to upload a file or folder
whose name matches an online one except for case
("case-insensitive match" errors), so of ``Plan.txt`` and ``plan.txt`` in
one folder only one reaches OneDrive.

Files the client leaves out on purpose (its default ``skip_file``) are not
reported. The check runs before the client, so it covers every local item in the
chosen folders, not only new ones.
"""

import os
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models import (
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
    FolderState,
    SelectiveSync,
)

MAX_PATH_LENGTH = 400
"""The client's limit for work or school accounts; personal accounts allow
430. The account type is only known online, so the lower limit is used."""

_RESERVED = frozenset(
    {".lock", "desktop.ini", "con", "prn", "aux", "nul"}
    | {f"com{n}" for n in range(10)}
    | {f"lpt{n}" for n in range(10)}
)
_INVALID_PATTERN = re.compile(r'^\s+|\s$|\.$|[<>:"|?*/\\]')
_HTML_CODE = re.compile(r"&#[0-9]{1,4};")
_SKIPPED_FILES = re.compile(r"~.*|\.~.*|.*\.tmp|.*\.swp|.*\.partial", re.I | re.S)
"""The client's default ``skip_file`` (``~*|.~*|*.tmp|*.swp|*.partial``,
matched without regard to case by ``wild2regex``), which CloudSync does not
change: such files are left out on purpose, not refused."""


def _reserved(lowered: str) -> bool:
    """``isReservedMicrosoftName``: exactly, or before the first dot."""
    if lowered in _RESERVED:
        return True
    first_dot = lowered.find(".")
    return first_dot > 0 and lowered[:first_dot] in _RESERVED


def invalid_name_reason(name: str, *, at_root: bool) -> str | None:
    """Why the client would refuse this file or folder name, if it would.

    ``name`` is as Python reads it from the disk: bytes that are not UTF-8
    appear as surrogate escapes.
    """
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return "not valid UTF-8"
    lowered = name.lower()
    if _reserved(lowered):
        return "a name reserved by Windows or OneDrive"
    if lowered.startswith("~$"):
        return "starts with ~$"
    if "_vti_" in lowered:
        return "contains _vti_"
    if lowered[:1].isspace():
        return "starts with a space"
    if lowered[-1:].isspace():
        return "ends with a space"
    if lowered.endswith("."):
        return "ends with a dot"
    found = _INVALID_PATTERN.search(lowered)
    if found is not None:
        return f"contains {found.group()}"
    if at_root and lowered == "forms":
        return "named forms at the top of OneDrive"
    if "\n" in name:
        return "contains a line break"
    if _HTML_CODE.search(name):
        return "contains an HTML character code (&#…;)"
    if any(unicodedata.category(c) == "Cc" for c in name):
        return "contains a control character"
    return None


def path_length(relative: PurePosixPath) -> int:
    """The length the client measures: ``./<path>``, in characters.

    The client counts graphemes; a letter with combining accents counts
    once there and several times here, so a path near the limit may be
    reported although the client would accept it.
    """
    return len(f"./{relative}")


def _readable(text: str) -> str:
    """``text`` with undecodable bytes shown as U+FFFD, for display."""
    return os.fsencode(text).decode("utf-8", errors="replace")


def _issue(
    problem: CompatibilityProblem, path: PurePosixPath, detail: str
) -> CompatibilityIssue:
    return CompatibilityIssue(problem, PurePosixPath(_readable(str(path))), detail)


def onedrive_compatibility(
    root: Path,
    selection: SelectiveSync,
    *,
    cancelled: Callable[[], bool] = lambda: False,
) -> CompatibilityReport | None:
    """The items under ``root`` the client would not upload as they are.

    Only the chosen folders are read. Symbolic links to folders are checked
    by name but not followed, to avoid loops. Returns None if ``cancelled``
    became true meanwhile.

    Raises:
        OSError: ``root`` cannot be read.
    """
    issues: list[CompatibilityIssue] = []
    checked = 0
    pending: list[PurePosixPath] = [PurePosixPath()]
    while pending:
        if cancelled():
            return None
        folder = pending.pop()
        directory = root.joinpath(*folder.parts)
        try:
            entries = list(os.scandir(directory))
        except OSError:
            if not folder.parts:
                raise
            continue  # vanished or unreadable meanwhile: nothing to report
        by_case: defaultdict[str, list[str]] = defaultdict(list)
        for entry in entries:
            relative = folder / entry.name
            try:
                is_dir = entry.is_dir(follow_symlinks=True)
                is_link = entry.is_symlink()
            except OSError:
                continue
            if is_dir:
                if selection.state_of(relative) is FolderState.EXCLUDED:
                    continue
            elif not selection.synchronizes(relative) or _SKIPPED_FILES.fullmatch(
                entry.name
            ):
                continue
            checked += 1
            by_case[entry.name.lower()].append(entry.name)
            reason = invalid_name_reason(entry.name, at_root=not folder.parts)
            if reason is not None:
                issues.append(
                    _issue(CompatibilityProblem.INVALID_NAME, relative, reason)
                )
                continue
            length = path_length(relative)
            if length >= MAX_PATH_LENGTH:
                issues.append(
                    _issue(
                        CompatibilityProblem.PATH_TOO_LONG,
                        relative,
                        f"{length} characters",
                    )
                )
                continue
            if is_dir and not is_link:
                pending.append(relative)
        for names in by_case.values():
            if len(names) > 1:
                first, *others = sorted(names)
                issues.append(
                    _issue(
                        CompatibilityProblem.CASE_CONFLICT,
                        folder / first,
                        "also " + ", ".join(map(_readable, others)),
                    )
                )
    return CompatibilityReport(tuple(issues), checked)
