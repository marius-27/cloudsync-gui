"""Recognizes rclone's messages the application has to react to."""

import re
from dataclasses import dataclass, replace
from pathlib import PurePosixPath

from cloudsync_gui.domain.models import (
    PreviewAction,
    PreviewTally,
    SyncPreview,
    TransferProgress,
    TransferSummary,
)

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


_NETWORK_MARKERS = (
    "dial tcp",
    "no such host",
    "network is unreachable",
    "connection refused",
    "connection reset by peer",
    "i/o timeout",
    "TLS handshake timeout",
    "cannot assign requested address",
    "server misbehaving",
)
"""Go's network errors as rclone v1.76.0 reports them, for example
``couldn't fetch token: Post "https://oauth2.googleapis.com/token": dial tcp
…: connect: cannot assign requested address`` (seen with the network cut
off). A token that cannot be fetched for this reason is not an expired
sign-in: rclone asks for "config reconnect" only when Google refuses it."""


def is_network_failure(text: str) -> bool:
    """Whether an rclone log line says Google could not be reached."""
    return any(marker in text for marker in _NETWORK_MARKERS)


_RATE_LIMIT_MARKERS = (
    "rateLimitExceeded",
    "RateLimitExceeded",
    "Rate Limit Exceeded",
    "Error 429",
    "Too Many Requests",
    "Quota exceeded for quota metric",
)
"""Google's answers when it slows an account down, as rclone prints them
(``googleapi: Error 403: User rate limit exceeded., userRateLimitExceeded``,
``Error 429: Too Many Requests``). rclone's drive backend retries these by
itself, quietly (debug level); they reach the log only when the retries ran
out. Not seen live: Google cannot be made to limit an account on demand."""


def is_rate_limited(text: str) -> bool:
    """Whether an rclone log line says Google refused requests for a while."""
    return any(marker in text for marker in _RATE_LIMIT_MARKERS)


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


_CONFLICT = re.compile(r"New or changed in both paths\s+- (?P<path>.+)$")
_RENAMED = re.compile(
    r"- Path(?P<side>[12])\s+Renaming Path[12] copy\s+- (?P<path>.+)$"
)
_WINNER = re.compile(
    r"- Path(?P<side>[12])\s+Not renaming Path[12] copy, "
    r"as it was determined the winner - (?P<path>.+)$"
)


@dataclass(frozen=True, slots=True)
class BisyncConflict:
    """A file bisync found changed on both sides, and where each version went.

    Paths are relative to the synchronized folders. A version's place is
    None when bisync did not say (the run may have stopped first).
    """

    path: PurePosixPath
    local_version: PurePosixPath | None = None
    online_version: PurePosixPath | None = None


def _names(spec: str, path: str) -> bool:
    """Whether bisync's ``spec`` (its side's root, then ``path``) is ``path``."""
    return spec == path or spec.endswith(("/" + path, ":" + path))


class BisyncConflictReader:
    """Follows the lines rclone v1.76.0 bisync prints for each conflict.

    Seen with ``--conflict-loser num --conflict-suffix conflict``::

        NOTICE: - WARNING  New or changed in both paths  - notes/plan.txt
        NOTICE: - Path1    Renaming Path1 copy  - /home/u/Drive/notes/plan.txt.conflict1
        NOTICE: - Path2    Renaming Path2 copy  - gdrive:/notes/plan.txt.conflict2

    The numbers are not fixed: an older ``.conflict1`` pushes the next pair
    to ``.conflict3``/``.conflict4``. With a winner (``--conflict-resolve
    newer``, ``path1``, ``path2``), the winning side says "Not renaming
    Path<n> copy, as it was determined the winner" and keeps the name.
    Path1 is always the local folder, Path2 Google Drive.
    """

    def __init__(self, suffix: str) -> None:
        self._suffix = suffix
        self._found: list[BisyncConflict] = []

    def feed(self, text: str) -> None:
        conflict = _CONFLICT.search(text)
        if conflict is not None:
            path = PurePosixPath(conflict["path"])
            if path.parts and not path.is_absolute() and ".." not in path.parts:
                self._found.append(BisyncConflict(path))
            return
        if not self._found:
            return
        current = self._found[-1]
        renamed = _RENAMED.search(text)
        winner = _WINNER.search(text)
        found = renamed or winner
        if found is None:
            return
        place: PurePosixPath | None = None
        if winner is not None and _names(winner["path"], str(current.path)):
            place = current.path
        elif renamed is not None:
            copy = re.search(
                rf"{re.escape(str(current.path))}\.{re.escape(self._suffix)}\d+$",
                renamed["path"],
            )
            if copy is not None and _names(renamed["path"], copy.group()):
                place = PurePosixPath(copy.group())
        if place is None:
            return
        local = found["side"] == "1"
        self._found[-1] = (
            replace(current, local_version=place)
            if local
            else replace(current, online_version=place)
        )

    def result(self) -> tuple[BisyncConflict, ...]:
        return tuple(self._found)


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


_COPIED = re.compile(r": Copied \((?:new|replaced existing)\)\s*$")
_DELETED = re.compile(r": Deleted\s*$")
_BACKED_UP = re.compile(r": Moved into backup dir\s*$")
"""bisync with ``--backup-dir1``: a local file deleted because it was
deleted online is moved aside instead (seen with v1.76.0)."""
_BYTES = re.compile(
    r"^Transferred:\s+(?P<done>[\d.]+) (?P<unit>[KMGTP]?i?B) / [\d.]+ [KMGTP]?i?B,"
)
_UNITS = {"B": 1, "KiB": 1024, "MiB": 1024**2, "GiB": 1024**3, "TiB": 1024**4}


class TransferReader:
    """Counts what a real run of rclone v1.76.0 did, from its ``-v`` lines.

    ``towards`` is where copies go for a one-way run (``"local"`` for a
    download, ``"online"`` for an upload). For bisync (None), each phase
    starts with "Do queued copies to - Path<n>" (or "copying files to -
    Path<n>" for --resync); the copies and deletions after it happen on
    that side. Path1 is the local folder. The statistics block gives one
    total for all bytes copied.
    """

    def __init__(self, towards: str | None) -> None:
        if towards not in (None, "local", "online"):
            raise ValueError(f"Unknown direction: {towards}")
        self._towards = towards
        self._two_way = towards is None
        """In one-way copies a move into the backups is a replaced file (D13),
        not a deletion."""
        self._counts = {"uploaded": 0, "downloaded": 0, "local": 0, "online": 0}
        self._bytes: int | None = None

    def feed(self, text: str) -> None:
        side = _DRY_RUN_SIDE.search(text)
        if side is not None:
            self._towards = "local" if side["side"] == "1" else "online"
            return
        size = _BYTES.search(text.strip())
        if size is not None:
            self._bytes = round(float(size["done"]) * _UNITS.get(size["unit"], 1))
            return
        if self._towards is None:
            return
        if _COPIED.search(text):
            key = "downloaded" if self._towards == "local" else "uploaded"
            self._counts[key] += 1
        elif _DELETED.search(text) or (self._two_way and _BACKED_UP.search(text)):
            self._counts[self._towards] += 1

    def result(self) -> TransferSummary:
        return TransferSummary(
            uploaded=self._counts["uploaded"],
            downloaded=self._counts["downloaded"],
            deleted_locally=self._counts["local"],
            deleted_online=self._counts["online"],
            bytes_transferred=self._bytes,
        )


_STATISTICS = (
    "Transferred:",
    "Checks:",
    "Deleted:",
    "Renamed:",
    "Elapsed time:",
    "Errors:",
    "Transferring:",
    "*",
)


def failure_detail(lines: tuple[str, ...]) -> str:
    """The line of rclone's last output that best explains a failure.

    With ``-v`` and statistics the last line is no longer the error: the
    newest ERROR/CRITICAL or "Failed" line is taken, else the newest line
    that is neither INFO nor statistics.
    """
    for line in reversed(lines):
        if "ERROR" in line or "CRITICAL" in line or "Failed" in line:
            return line.strip()
    for line in reversed(lines):
        text = line.strip()
        if text and "INFO" not in text and not text.startswith(_STATISTICS):
            if text.rstrip(":").endswith("NOTICE"):
                continue
            return text
    return ""


_PROGRESS_BYTES = re.compile(
    r"^Transferred:\s+(?P<done>[\d.]+) (?P<done_unit>[KMGTP]?i?B) / "
    r"(?P<total>[\d.]+) (?P<total_unit>[KMGTP]?i?B), [^,]*, "
    r"(?P<rate>[\d.]+) (?P<rate_unit>[KMGTP]?i?B)/s, ETA (?P<eta>\S+)"
)
_PROGRESS_FILES = re.compile(r"^Transferred:\s+(?P<done>\d+) / (?P<total>\d+),")
_ETA_PART = re.compile(r"(\d+(?:\.\d+)?)([dhms])")
_ETA_SECONDS = {"d": 86400, "h": 3600, "m": 60, "s": 1}


def _size(number: str, unit: str) -> int:
    return round(float(number) * _UNITS.get(unit, 1))


def _eta(text: str) -> int | None:
    """rclone's ``1h2m3s``-style time left; None for ``-`` (unknown)."""
    parts = _ETA_PART.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    return round(sum(float(n) * _ETA_SECONDS[u] for n, u in parts))


class ProgressReader:
    """Follows rclone's statistics blocks (``--stats``) during a transfer.

    Seen with v1.76.0, every interval::

        Transferred:   	      672 KiB / 1.144 MiB, 57%, 383.995 KiB/s, ETA 1s
        Checks:                 0 / 0, -, Listed 3
        Transferred:            0 / 3, 0%

    :meth:`feed` returns the progress whenever a line changed it.
    """

    def __init__(self) -> None:
        self._progress = TransferProgress()

    def feed(self, text: str) -> TransferProgress | None:
        line = text.strip()
        found = _PROGRESS_BYTES.search(line)
        if found is not None:
            self._progress = replace(
                self._progress,
                bytes_done=_size(found["done"], found["done_unit"]),
                bytes_total=_size(found["total"], found["total_unit"]),
                bytes_per_second=_size(found["rate"], found["rate_unit"]),
                seconds_left=_eta(found["eta"]),
            )
            return self._progress
        files = _PROGRESS_FILES.search(line)
        if files is not None:
            self._progress = replace(
                self._progress,
                files_done=int(files["done"]),
                files_total=int(files["total"]),
            )
            return self._progress
        return None
