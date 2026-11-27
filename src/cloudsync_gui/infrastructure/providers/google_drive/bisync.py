"""The options every two-way synchronization (``rclone bisync``) runs with.

Path1 is always the local folder and Path2 the Drive folder, so "1" and "2"
in rclone's options and messages always mean local and online.
"""

from dataclasses import dataclass
from enum import StrEnum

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
            "conflict",
            "--compare",
            "size,modtime",
            # After a less serious error or an interruption, the next run
            # retries from the saved listings instead of requiring --resync.
            "--resilient",
            "--recover",
            "--max-lock",
            f"{self.max_lock_minutes}m",
        )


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
