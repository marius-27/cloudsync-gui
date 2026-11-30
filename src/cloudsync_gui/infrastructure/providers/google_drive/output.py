"""Recognizes rclone's messages the application has to react to."""

import re
from dataclasses import dataclass

from cloudsync_gui.domain.models import PreviewAction, PreviewTally, SyncPreview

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


_UNEXPORTABLE_DOCUMENT = re.compile(
    r'Skipping unexportable google document "'
    r'(?P<mime>application/vnd\.google-apps\.[a-zA-Z0-9._-]+)"\.'
)


def unexportable_document_type(text: str) -> str | None:
    """The native document type rclone v1.76.0 says it skipped, if any.

    rclone logs this notice at most once per process; its absence is not
    proof that every remote object was exported.
    """
    match = _UNEXPORTABLE_DOCUMENT.search(text)
    return match["mime"] if match else None


_DUPLICATE_NOTICE = re.compile(
    r"(?:NOTICE|ERROR): (?P<path>.+): Duplicate (?:object|directory) "
    r"found in (?:source|destination) - ignoring\s*$"
)


def duplicate_notice(text: str) -> str | None:
    """The first duplicate's path from rclone's copy/sync notice, if present.

    This is a report from an operation already in progress, not a preflight
    or an exhaustive scan of Drive.
    """
    match = _DUPLICATE_NOTICE.search(text)
    if match:
        return match["path"]
    if "Duplicate line (keeping latest):" in text:
        return ""
    return None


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


_DRY_RUN_SKIP = re.compile(
    r"NOTICE: (?P<path>.+): Skipped "
    r"(?P<what>copy|move into backup dir|move|delete) as --dry-run is set"
)
"""One action of a dry run (checked with rclone v1.76.0, copy and bisync).
"move into backup dir" is a deletion that keeps the file in the backup."""

_DRY_RUN_SIDE = re.compile(
    r"(?:copying files to|Do queued copies to)\s+- Path(?P<side>[12])\b"
)
"""bisync's heading before the actions on one side (``--resync``, then
regular runs); Path1 is the local folder, Path2 Google Drive."""


class DryRunReader:
    """Turns the lines of an ``rclone … --dry-run`` into a preview.

    ``towards`` says where a copy goes for a one-way transfer: ``"local"``
    for a download, ``"online"`` for an upload. For a two-way run (None),
    bisync's own headings say which side the following copies go to.
    A ``move`` is the backup of a local file about to be replaced (D13).
    """

    def __init__(self, towards: str | None) -> None:
        if towards not in (None, "local", "online"):
            raise ValueError(f"Unknown direction: {towards}")
        self._towards = towards
        self._tally = PreviewTally()

    def feed(self, text: str) -> None:
        side = _DRY_RUN_SIDE.search(text)
        if side is not None:
            self._towards = "local" if side["side"] == "1" else "online"
            return
        skipped = _DRY_RUN_SKIP.search(text)
        if skipped is None or self._towards is None:
            return
        path, what = skipped["path"], skipped["what"]
        local = self._towards == "local"
        if what == "copy":
            action = PreviewAction.DOWNLOAD if local else PreviewAction.UPLOAD
        elif what in ("delete", "move into backup dir"):
            action = (
                PreviewAction.DELETE_LOCAL if local else PreviewAction.DELETE_ONLINE
            )
        elif local:
            action = PreviewAction.REPLACE_LOCAL
        else:
            return  # no backups are made online (D14)
        self._tally.add(action, path)

    def result(self) -> SyncPreview:
        return self._tally.result()


_ACCESS_FAILURE = re.compile(
    r"Access test failed: Path1 count (?P<local>\d+), Path2 count (?P<online>\d+)"
)


_EMPTY_SIDE = re.compile(r"Empty current Path(?P<side>[12]) listing")


@dataclass(frozen=True, slots=True)
class AccessFailure:
    """bisync found one side unusable before changing anything (v1.76.0).

    Either ``--check-access`` missed the check file ("Access test failed:
    Path1 count 1, Path2 count 0 - .cloudsync-check"), or a whole side was
    empty ("Empty current Path2 listing. Cannot sync to an empty
    directory"), which bisync refuses by itself.
    """

    found_locally: bool
    found_online: bool
    side_empty: bool = False


def access_failure(text: str) -> AccessFailure | None:
    """The unusable side reported on this line, if any."""
    found = _ACCESS_FAILURE.search(text)
    if found is not None:
        return AccessFailure(
            found_locally=int(found["local"]) > 0,
            found_online=int(found["online"]) > 0,
        )
    empty = _EMPTY_SIDE.search(text)
    if empty is not None:
        local_empty = empty["side"] == "1"
        return AccessFailure(
            found_locally=not local_empty,
            found_online=local_empty,
            side_empty=True,
        )
    return None
