"""What the OneDrive client v2.5.12 synchronizes, for the rules this
application writes: a test oracle transcribed from its source.

No D compiler is available to run the client's own filtering, and the client
cannot filter without an account, so the branches our rules reach are
transcribed from ``src/clientSideFiltering.d`` and ``src/util.d`` of
v2.5.12, keeping their structure and quirks:

* ``isDirNameExcluded`` with ``skip_dir`` (``wild2regex``: anchored,
  case-insensitive, ``|`` separating alternatives; candidates with and without
  a leading and a trailing ``/``; with ``skip_dir_strict_match = false``,
  every path segment is tried as well);
* ``isPathExcluded`` with ``sync_list`` rules starting with ``/`` and without
  ``*`` (exact segments, "parent root path match", ``isSyncListPrefixMatch``,
  an exclusion that matched always winning), the only kind written.

The client skips everything below a directory it excludes, so a file counts
as synchronized only if no folder above it is excluded either.
"""

import re
from pathlib import PurePosixPath

_WILD = {
    "*": ".*",
    ".": r"\.",
    "?": ".",
    "|": "$|^",
    "+": r"\+",
    " ": r"\s",
    "/": r"\/",
    "(": r"\(",
    ")": r"\)",
    "[": r"\[",
    "]": r"\]",
    "{": r"\{",
    "}": r"\}",
    "^": r"\^",
    "$": r"\$",
}


def wild2regex(pattern: str) -> re.Pattern[str]:
    """``util.d: wild2regex``: the whole value, ``|`` between alternatives."""
    return re.compile(
        "^" + "".join(_WILD.get(c, c) for c in pattern) + "$", re.IGNORECASE
    )


def dir_name_excluded(path: str, skip_dir: str, *, strict: bool = False) -> bool:
    """``clientSideFiltering.d: isDirNameExcluded``."""
    if not any(entry.strip() for entry in skip_dir.split("|")):
        return False
    mask = wild2regex(skip_dir)
    name = path[2:] if path.startswith("./") else path
    candidates: list[str] = []
    for candidate in (name, name[1:] if name.startswith("/") else "/" + name):
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    expanded: list[str] = []
    for candidate in candidates:
        for variant in (
            candidate,
            candidate + "/"
            if len(candidate) > 1 and not candidate.endswith("/")
            else "",
        ):
            if variant and variant not in expanded:
                expanded.append(variant)
    if any(mask.match(candidate) for candidate in expanded):
        return True
    if not strict:
        for candidate in expanded:
            for segment in reversed(PurePosixPath(candidate).parts):
                if segment != "/" and mask.match(segment):
                    return True
    return False


def _segments(text: str) -> list[str]:
    return [segment for segment in text.strip().split("/") if segment]


def path_excluded(path: str, sync_list: list[str]) -> bool:
    """``clientSideFiltering.d: isPathExcluded``, for rules starting with
    ``/`` (after any ``!``/``-``) and without ``*``."""
    if path == "." or not sync_list:
        return False
    path = "/" + str(PurePosixPath(path.lstrip("/")))
    path_segments = _segments(path)
    includes = [rule for rule in sync_list if rule[0] not in "!-"]
    exclude_exact = exclude_parent = False
    final_result = True
    for entry in sync_list:
        excluding = entry[0] in "!-"
        rule = entry[1:] if excluding else entry
        assert rule.startswith("/") and "*" not in rule, "outside the transcription"
        rule_segments = _segments(rule)
        if rule_segments == path_segments:
            if not excluding:
                final_result = False
                break
            exclude_exact = True
            final_result = True
        elif rule_segments and path_segments and rule_segments[0] == path_segments[0]:
            # "parent root path match"
            if len(path_segments) > 1:
                if (
                    len(rule_segments) <= len(path_segments)
                    and path_segments[: len(rule_segments)] == rule_segments
                ):
                    if not excluding:
                        final_result = False
                        break
                    exclude_parent = True
                    final_result = True
            else:
                # "No more segments to check": the parent itself matches.
                if not excluding:
                    final_result = False
                    break
                exclude_parent = True
                final_result = True
        if not excluding and _prefix_match(path, includes):
            final_result = False
            break
    if exclude_exact or exclude_parent:
        final_result = True
    return final_result


def _prefix_match(path: str, includes: list[str]) -> bool:
    """``clientSideFiltering.d: isSyncListPrefixMatch``."""
    prefix = path if path.endswith("/") else path + "/"
    for entry in includes:
        rule = entry[:-2] if entry.endswith("/*") else entry
        with_slash = rule if rule.endswith("/") else rule + "/"
        if with_slash.startswith(prefix) or prefix.startswith(with_slash):
            return True
    return False


def sync_list_rules(text: str | None) -> list[str]:
    """The rules of a ``sync_list`` file: comments and blank lines dropped."""
    if text is None:
        return []
    lines = (line.strip() for line in text.splitlines())
    return [line for line in lines if line and not line.startswith(("#", ";"))]


def synchronizes(file: str, sync_list: str | None, skip_dir: str) -> bool:
    """Whether the client synchronizes ``file`` (relative to ``sync_dir``)."""
    rules = sync_list_rules(sync_list)
    parts = PurePosixPath(file).parts
    for depth in range(1, len(parts)):
        folder = "/".join(parts[:depth])
        if dir_name_excluded(folder, skip_dir):
            return False
        if path_excluded(folder, rules):
            return False
    return not path_excluded(file, rules)
