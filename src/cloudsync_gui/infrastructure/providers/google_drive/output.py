"""Recognizes rclone's messages the application has to react to."""

import re
from dataclasses import dataclass

_AUTHENTICATION_MARKERS = (
    "config reconnect",
    "invalid_grant",
    "empty token found",
    "Token has been expired or revoked",
)
"""rclone v1.76.0 asks for "rclone config reconnect" whenever it cannot get a
token ("failed to get token - please run: …", "empty token found - please
run …"); Google answers ``invalid_grant`` for an expired or revoked one."""


def is_authentication_failure(text: str) -> bool:
    """Whether an rclone log line says the Google sign-in must be renewed."""
    return any(marker in text for marker in _AUTHENTICATION_MARKERS)


_TOO_MANY_DELETES = re.compile(
    r"Safety abort: too many deletes \(>(?P<percent>\d+)%, "
    r"(?P<count>\d+) of (?P<total>\d+)\) on (?P<side>Path[12])"
)
_CONFLICT_MARKER = "New or changed in both paths"


@dataclass(frozen=True, slots=True)
class MassDeletion:
    """bisync stopped because a run would delete too much (``--max-delete``).

    Nothing was changed. rclone names the side where the files disappeared
    (seen with v1.76.0: files deleted in Path2 are reported "on Path2");
    the run would have deleted them on the other side too. Path1 is always
    the local folder, Path2 Drive.
    """

    percent: int
    count: int
    total: int
    found_locally: bool
    """True if the files disappeared from this computer (and would have been
    deleted in Drive); False if they disappeared from Drive."""


def mass_deletion(text: str) -> MassDeletion | None:
    """The ``--max-delete`` safety abort reported on this line, if any.

    rclone v1.76.0 prints, then exits with code 1: ``ERROR : Safety abort:
    too many deletes (>50%, 5 of 7) on Path2 "…". Run with --force if
    desired.``
    """
    match = _TOO_MANY_DELETES.search(text)
    if match is None:
        return None
    return MassDeletion(
        percent=int(match["percent"]),
        count=int(match["count"]),
        total=int(match["total"]),
        found_locally=match["side"] == "Path1",
    )


def conflict_name(text: str) -> str | None:
    """The file a bisync line reports as changed on both sides, if any.

    ``NOTICE: - WARNING  New or changed in both paths  - notes/plan.txt``;
    both versions are then kept, renamed ``….conflict1`` and ``….conflict2``.
    """
    if _CONFLICT_MARKER not in text:
        return None
    name = text.rsplit(" - ", 1)[-1].strip()
    return name or None


_STATE_LOST_MARKERS = (
    "cannot find prior Path1 or Path2 listings",
    "must run --resync",
)
"""v1.76.0, when the listings of the last run are missing or were set aside
after a critical error: "Bisync critical error: cannot find prior Path1 or
Path2 listings, likely due to critical error on prior run". It still adds
"Error is retryable without --resync due to --resilient mode", but every
retry fails the same way until a --resync."""

_LOCK_FOUND_MARKER = "prior lock file found"


def needs_resync(text: str) -> bool:
    """Whether bisync says its saved state is gone and only --resync helps."""
    lowered = text.lower()
    return any(marker.lower() in lowered for marker in _STATE_LOST_MARKERS)


def lock_found(text: str) -> bool:
    """Whether bisync refused to run because of another run's lock file."""
    return _LOCK_FOUND_MARKER in text
