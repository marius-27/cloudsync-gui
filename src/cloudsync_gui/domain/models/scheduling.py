"""When an account synchronizes by itself (FR-04): intervals, changes, retries.

Engines with a continuous mode of their own (the OneDrive client's
``--monitor``) decide this themselves. For the others (rclone) the
application runs the engine once at a time, and these rules say when the
next run is due. Everything here is a pure calculation, so it can be
tested without clocks or timers.
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.account import CloudAccount
from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.domain.models.sync_status import SyncState, SyncStatus
from cloudsync_gui.domain.models.sync_target import SyncDirection

DEFAULT_CHANGE_DELAY = 15
"""Seconds without further local changes before they are synchronized.

Saving a document often writes several files in a row (a temporary file,
the document, a backup); waiting for a quiet moment sends them in one run.
"""

DEFAULT_RUN_ECHO = 2
"""Seconds after a run during which local changes are taken for the
engine's own writes. They reach the application just before the engine
ends (measured with rclone v1.76.0), but both pass through the same event
loop; a user's edit in this short moment is sent at the next interval."""

MAX_PARALLEL_RUNS = 2
"""Scheduled runs at the same time, all accounts together. Further runs
wait their turn: each run lists whole folders and transfers files, and
several at once compete for bandwidth and the cloud's rate limits. Runs the
user starts never wait, and continuous engines are not counted."""

_CONTINUOUS_ENGINES = frozenset({ProviderType.ONEDRIVE})
"""Services whose engine runs continuously by itself (``onedrive --monitor``)."""


def has_continuous_mode(provider: ProviderType) -> bool:
    """Whether the service's engine keeps itself in sync once started.

    For the others the application's scheduler repeats single runs.
    """
    return provider in _CONTINUOUS_ENGINES


def _check_seconds(name: str, value: object, minimum: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise DomainValidationError(
            f"{name} must be a whole number of seconds, at least {minimum}"
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class RetryPolicy:
    """How long to wait before trying again after a failed run.

    The wait doubles after each failure in a row, from ``first_delay`` up to
    ``max_delay`` (exponential backoff): a short network problem is retried
    soon, a long outage does not make the engine run every minute.
    """

    first_delay: int = 60
    max_delay: int = 30 * 60
    factor: int = 2

    def __post_init__(self) -> None:
        _check_seconds("first_delay", self.first_delay, 1)
        _check_seconds("max_delay", self.max_delay, self.first_delay)
        if isinstance(self.factor, bool) or not isinstance(self.factor, int):
            raise DomainValidationError("factor must be a whole number")
        if self.factor < 1:
            raise DomainValidationError("factor must be at least 1")

    def delay_after(self, failures: int) -> int:
        """Seconds to wait after ``failures`` failed runs in a row (>= 1)."""
        if failures < 1:
            raise ValueError("There is no retry delay without a failure")
        delay = self.first_delay
        for _ in range(failures - 1):
            delay *= self.factor
            if delay >= self.max_delay:
                return self.max_delay
        return min(delay, self.max_delay)


@dataclass(frozen=True, slots=True, kw_only=True)
class SchedulePolicy:
    """When one account's next run is due."""

    interval_seconds: int
    """Regular runs, to pick up online changes (the account's interval)."""
    watch_local_changes: bool
    """Whether a local change triggers an earlier run. Only useful when
    local changes are sent online, i.e. not for download-only accounts."""
    engine_writes_locally: bool = True
    """Whether a run changes the local folder itself (it downloads). If it
    does not (upload-only), any change during a run is the user's."""
    change_delay_seconds: int = DEFAULT_CHANGE_DELAY
    run_echo_seconds: int = DEFAULT_RUN_ECHO
    retry: RetryPolicy = field(default_factory=RetryPolicy)

    def __post_init__(self) -> None:
        _check_seconds("interval_seconds", self.interval_seconds, 1)
        _check_seconds("change_delay_seconds", self.change_delay_seconds, 0)
        _check_seconds("run_echo_seconds", self.run_echo_seconds, 0)

    @classmethod
    def for_account(cls, account: CloudAccount) -> SchedulePolicy:
        """The policy that follows the account's own settings."""
        return cls(
            interval_seconds=account.sync_target.interval_seconds,
            watch_local_changes=(
                account.sync_target.direction is not SyncDirection.DOWNLOAD_ONLY
            ),
            engine_writes_locally=(
                account.sync_target.direction is not SyncDirection.UPLOAD_ONLY
            ),
        )

    def next_run(
        self, *, now: datetime, last_run_at: datetime | None, failures: int = 0
    ) -> datetime:
        """When the next regular or retry run is due.

        ``last_run_at`` is when the last run ended (successfully or not);
        without one the account has never run since the start and is due
        now. After failures the retry delay replaces the interval, but is
        never longer than it: a retry is never later than a regular run.
        """
        if last_run_at is None:
            return now
        wait = self.interval_seconds
        if failures > 0:
            wait = min(wait, self.retry.delay_after(failures))
        return max(now, last_run_at + timedelta(seconds=wait))

    def change_run(
        self, *, last_change_at: datetime, regular_run_at: datetime | None = None
    ) -> datetime:
        """When local changes made up to ``last_change_at`` should be sent.

        Every new change moves this later (debounce), so a burst of changes
        is sent in one run once it is over. It is never later than the
        regular run already planned (``regular_run_at``).
        """
        due = last_change_at + timedelta(seconds=self.change_delay_seconds)
        return due if regular_run_at is None else min(due, regular_run_at)

    def is_engine_echo(self, *, changed_at: datetime, run_ended_at: datetime) -> bool:
        """Whether a change noticed right after a run is the engine's own."""
        return changed_at - run_ended_at < timedelta(seconds=self.run_echo_seconds)


def needs_the_user(status: SyncStatus) -> bool:
    """Whether a failed account must wait for the user instead of a retry.

    An expired sign-in or a reconciliation to confirm cannot be fixed by
    trying again; retrying would only repeat the same question.
    """
    return status.state is SyncState.ERROR and (
        status.sign_in_required or status.reconciliation_required
    )
