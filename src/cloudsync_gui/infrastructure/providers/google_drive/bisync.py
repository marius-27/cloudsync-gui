"""The options every two-way synchronization (``rclone bisync``) runs with.

Path1 is always the local folder and Path2 the Drive folder, so "1" and "2"
in rclone's options and messages always mean local and online.
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path

from cloudsync_gui.domain.models import ConflictPolicy
from cloudsync_gui.infrastructure.permissions import write_private_file

_log = logging.getLogger(__name__)

DEFAULT_MAX_DELETE_PERCENT = 50
"""bisync's own default, made explicit: a run that would delete more than
half of the files on either side stops without changing anything."""

MINIMUM_MAX_LOCK_MINUTES = 2
"""rclone raises shorter ``--max-lock`` values to 2 minutes (v1.76.0)."""

DEFAULT_MAX_LOCK_MINUTES = 2
"""A lock file left by a crashed run counts as expired after this long, so
the next run can continue instead of being blocked forever. Runs of this
application are never parallel for one account (it holds its own lock)."""

STATE_FILE_NAME_LIMIT = 255
"""Bytes in a file name on Linux file systems."""

LONGEST_STATE_FILE_SUFFIX = 32
"""Room kept for what bisync appends to the session name, such as
``.path1.lst-dry-new`` or ``.lck``, with a margin for future versions."""


RESYNC_MODE = "newer"
"""Which version wins in the initial reconciliation when a file differs on
the two sides (D15): the most recently modified one. The local loser goes to
the backup folder, the online one stays in Drive's version history."""

RECONCILED_MARKER = "cloudsync-reconciled.json"

ACCESS_CHECK_FILE = ".cloudsync-check"
"""Kept in the root of both folders of a two-way account. Before every
regular run bisync checks it is on both sides (``--check-access``) and
stops otherwise: a Drive folder moved, renamed or emptied online, or the
wrong local folder, would otherwise look like every file was deleted."""

ACCESS_CHECK_TEXT = (
    "CloudSync GUI checks that this file is in both the folder on your "
    "computer and the Google Drive folder before every two-way "
    "synchronization, and stops if it is missing on either side. Please do "
    "not delete or move it.\n"
)
"""Written into the working directory after a successful reconciliation."""


CONFLICT_SUFFIX = "conflict"
"""Renamed versions are ``<name>.conflict<n>`` (``--conflict-suffix``)."""


class ConflictResolution(StrEnum):
    """Which version wins when a file changed on both sides since the last run.

    The values are rclone's ``--conflict-resolve`` choices.
    """

    KEEP_BOTH = "none"
    """No winner: both versions are kept, renamed ``….conflict1`` (local) and
    ``….conflict2`` (online), and the user decides."""
    NEWER = "newer"
    LOCAL = "path1"
    ONLINE = "path2"


@dataclass(frozen=True, slots=True, kw_only=True)
class BisyncPolicy:
    """How bisync compares, protects and recovers; one per account.

    The defaults are the safest choices: nothing is ever decided for the
    user in a conflict, mass deletions stop the run, and interrupted runs
    recover by themselves instead of demanding a full ``--resync``.
    """

    max_delete_percent: int = DEFAULT_MAX_DELETE_PERCENT
    conflict_resolution: ConflictResolution = ConflictResolution.KEEP_BOTH
    max_lock_minutes: int = DEFAULT_MAX_LOCK_MINUTES

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_delete_percent, bool)
            or not isinstance(self.max_delete_percent, int)
            or not 1 <= self.max_delete_percent <= 100
        ):
            raise ValueError("The deletion limit must be 1 to 100 percent")
        if (
            isinstance(self.max_lock_minutes, bool)
            or not isinstance(self.max_lock_minutes, int)
            or self.max_lock_minutes < MINIMUM_MAX_LOCK_MINUTES
        ):
            raise ValueError(
                f"Lock files expire after at least {MINIMUM_MAX_LOCK_MINUTES} minutes"
            )

    def options(self) -> tuple[str, ...]:
        """The bisync command-line options for this policy."""
        return (
            # Explicit even where it is rclone's default, so a future rclone
            # with other defaults cannot change what a run does.
            "--max-delete",
            str(self.max_delete_percent),
            "--conflict-resolve",
            self.conflict_resolution.value,
            "--conflict-loser",
            "num",
            "--conflict-suffix",
            CONFLICT_SUFFIX,
            "--compare",
            "size,modtime",
            # After a less serious error or an interruption, the next run
            # retries from the saved listings instead of requiring --resync.
            "--resilient",
            "--recover",
            "--max-lock",
            f"{self.max_lock_minutes}m",
        )


RESOLUTION_FOR_POLICY: dict[ConflictPolicy, ConflictResolution] = {
    ConflictPolicy.ASK: ConflictResolution.KEEP_BOTH,
    ConflictPolicy.NEWER: ConflictResolution.NEWER,
    ConflictPolicy.LOCAL: ConflictResolution.LOCAL,
    ConflictPolicy.ONLINE: ConflictResolution.ONLINE,
}
"""The account's policy (D33) as bisync's ``--conflict-resolve``. Path1 is
the local folder; the loser is always kept (``--conflict-loser num``)."""


def state_name_length(path1: str, path2: str) -> int:
    """Bytes in the name bisync gives the state files of this folder pair.

    rclone joins the two paths with ``..`` after replacing separators, e.g.
    ``home_u_Drive..gdrive_Work`` (v1.76.0); the length is the same as that
    of the two paths plus two, give or take a leading slash.
    """
    return len(path1.encode()) + len(path2.encode()) + 2


def paths_fit_state_names(path1: str, path2: str) -> bool:
    """Whether bisync can store state for this pair at all.

    With longer paths every run fails with "file name too long" before
    looking at a single file (seen with v1.76.0).
    """
    return (
        state_name_length(path1, path2) + LONGEST_STATE_FILE_SUFFIX
        <= STATE_FILE_NAME_LIMIT
    )


def sign_in_fingerprint(refresh_token: str) -> str:
    """A one-way digest identifying one sign-in of an account.

    Every account's remote is called ``gdrive``, so bisync's listings do not
    say which Google account they describe. A new sign-in, possibly with a
    different Google user, gets a new refresh token; comparing digests tells
    the two apart without keeping a copy of the secret next to the listings.
    """
    return hashlib.sha256(refresh_token.encode()).hexdigest()


def _marker(workdir: Path) -> dict[str, object] | None:
    try:
        data = json.loads((workdir / RECONCILED_MARKER).read_text())
    except OSError, ValueError:
        return None
    return data if isinstance(data, dict) else None


def reconciled_with_other_folders(
    workdir: Path, local_path: Path, remote: str, sign_in: str, filters: str | None
) -> bool:
    """Whether this pair was reconciled, but for other chosen folders (D29):
    the filters changed, so a new confirmed reconciliation is needed."""
    data = _marker(workdir)
    return (
        data is not None
        and data.get("local") == str(local_path)
        and data.get("remote") == remote
        and data.get("sign_in") == sign_in
        and data.get("filters") != filters
    )


def reconciled_with_other_export_format(
    workdir: Path, local_path: Path, remote: str, sign_in: str, export_format: str
) -> bool:
    """Whether saved listings use another Google document export format."""
    data = _marker(workdir)
    return (
        data is not None
        and data.get("local") == str(local_path)
        and data.get("remote") == remote
        and data.get("sign_in") == sign_in
        and data.get("export_format", "office") != export_format
    )


def is_reconciled(
    workdir: Path,
    local_path: Path,
    remote: str,
    sign_in: str,
    filters: str | None = None,
    export_format: str = "office",
) -> bool:
    """Whether this exact pair, under this sign-in, has been reconciled.

    A marker for other folders (the account was pointed elsewhere) or for an
    earlier sign-in (perhaps another Google user's Drive) does not count:
    those listings say nothing about what is compared now, and using them
    would turn every difference into a copy or a deletion. The same holds for
    listings made with other filters (``filters``: their signature, None for
    none, as in markers written before selections existed). An unreadable or
    damaged marker counts as missing, so the safe answer is always "no".
    """
    data = _marker(workdir)
    return (
        data is not None
        and data.get("local") == str(local_path)
        and data.get("remote") == remote
        and data.get("sign_in") == sign_in
        and data.get("filters") == filters
        and data.get("export_format", "office") == export_format
    )


def mark_reconciled(
    workdir: Path,
    local_path: Path,
    remote: str,
    sign_in: str,
    at: datetime,
    filters: str | None = None,
    export_format: str = "office",
) -> None:
    """Record that the pair's initial reconciliation succeeded (0600 file).

    Raises:
        OSError: The marker could not be written.
    """
    content = json.dumps(
        {
            "local": str(local_path),
            "remote": remote,
            "sign_in": sign_in,
            "reconciled_at": at.isoformat(),
            # The first run copied the check file to the other side.
            "access_check": True,
            "filters": filters,
            "export_format": export_format,
        },
        indent=2,
    )
    write_private_file(workdir / RECONCILED_MARKER, content + "\n")


def access_check_ready(workdir: Path) -> bool:
    """Whether the check file is known to be on both sides (see
    :data:`ACCESS_CHECK_FILE`); pairs reconciled before it existed are not."""
    try:
        data = json.loads((workdir / RECONCILED_MARKER).read_text())
    except OSError, ValueError:
        return False
    return isinstance(data, dict) and data.get("access_check") is True


def mark_access_check_ready(workdir: Path) -> None:
    """Record that a successful run carried the check file to both sides.

    Raises:
        OSError: The marker could not be read or written.
    """
    marker = workdir / RECONCILED_MARKER
    data = json.loads(marker.read_text())
    if not isinstance(data, dict):
        raise OSError(f"{marker} is damaged")
    data["access_check"] = True
    write_private_file(marker, json.dumps(data, indent=2) + "\n")


def ensure_access_check_file(local_path: Path) -> bool:
    """Create the check file in the local folder if missing.

    Returns whether it had to be created. An existing file is never
    changed (it may be the copy the other side relies on).

    Raises:
        OSError: It could not be created.
    """
    path = local_path / ACCESS_CHECK_FILE
    if path.exists():
        return False
    with path.open("x") as file:
        file.write(ACCESS_CHECK_TEXT)
    return True


def forget_reconciliation(workdir: Path) -> None:
    """Drop the marker, so the next run asks for a new reconciliation.

    Raises:
        OSError: The marker exists but could not be removed.
    """
    (workdir / RECONCILED_MARKER).unlink(missing_ok=True)


LOCK_SUFFIX = ".lck"


def remove_stale_locks(workdir: Path) -> list[Path]:
    """Delete the lock files left by bisync runs that no longer exist.

    bisync writes ``<session>.lck`` (JSON with its PID) while it runs and
    deletes it at the end; a run that was killed or crashed leaves it, and
    every later run then refuses to start until it expires (``--max-lock``).
    Call this only while holding the account's own lock and after checking
    that no rclone process uses the account: then no bisync can be running
    on this working directory, and every lock in it is stale.

    Raises:
        OSError: A lock file could not be deleted.
    """
    removed: list[Path] = []
    for lock in sorted(workdir.glob(f"*{LOCK_SUFFIX}")):
        if not lock.is_file() or lock.is_symlink():
            continue
        try:
            owner = json.loads(lock.read_text()).get("PID", "?")
        except OSError, ValueError, AttributeError:
            owner = "?"
        lock.unlink()
        removed.append(lock)
        _log.info("Removed the lock left by bisync process %s: %s", owner, lock.name)
    return removed
