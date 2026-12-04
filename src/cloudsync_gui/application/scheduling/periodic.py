"""Keeping accounts in sync whose engine has no continuous mode (FR-04).

rclone performs one run and exits. While such an account is "started",
this scheduler starts a run, waits for it to end, and plans the next one
from the account's :class:`SchedulePolicy`. The account is looked up again
before every run, so a changed interval or direction applies at once and a
removed account is never synchronized again.

Where local changes are sent online (not download-only), the account's
folder is also watched while it is scheduled. A local change brings the
next run forward to a quiet moment after it (debounce): every further
change moves that moment later, so a burst of changes is sent in one run.
A change the user makes while a run goes (which may have listed the folder
already) is sent by a run planned the same way once that run ends.

After a failed run (or one that could not start) the account is tried
again sooner than its interval, waiting longer after each failure in a row
(exponential backoff, see :class:`RetryPolicy`); a successful run returns
to the interval.

Accounts are coordinated with each other: at most ``max_parallel``
scheduled runs go at once, and a run due meanwhile waits its turn; a run
refused because an account sharing its files is synchronizing starts as
soon as that one ends. Runs the user starts are counted but never wait.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

from cloudsync_gui.application.errors import (
    ApplicationError,
    OverlappingSyncError,
    SyncAlreadyRunningError,
)
from cloudsync_gui.application.scheduling.watching import LocalChangeWatcher
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    SchedulePolicy,
    SyncState,
    SyncStatus,
    needs_the_user,
)

_log = logging.getLogger(__name__)

RATE_LIMITED_RETRY_SECONDS = 15 * 60
"""The shortest wait after a run the service refused for a while (rate
limit): it counts the requests of the last minutes, sometimes of the day."""

NETWORK_SETTLE_SECONDS = 5
"""Wait after the network comes back before retrying: name resolution and
routes may need a moment after the connection itself."""

type Cancel = Callable[[], None]
type Schedule = Callable[[float, Callable[[], None]], Cancel]
"""``schedule(seconds, callback)`` runs ``callback`` once later, unless
cancelled (the infrastructure provides one built on Qt timers)."""
type Clock = Callable[[], datetime]
type AccountLookup = Callable[[AccountId], CloudAccount | None]
"""The account as currently saved; None once it has been removed."""


@dataclass(slots=True)
class _Entry:
    """One scheduled account."""

    cancel: Cancel | None = None
    """The pending timer, if a run is planned."""
    next_run_at: datetime | None = None
    """When the pending timer fires: the regular run, or earlier for changes."""
    regular_run_at: datetime | None = None
    """When the next regular (interval) run is due."""
    run_ended_at: datetime | None = None
    """When the last run of the account ended; changes right after it are
    the engine's own writes."""
    running: bool = False
    """A run of the account (scheduled or started by the user) is going."""
    waiting_for_user: bool = False
    """The last run needs the user (sign-in, reconciliation); no timer."""
    failures: int = 0
    """Runs in a row that failed or could not start; 0 after a success."""
    offline: bool = False
    """The last run failed because the service could not be reached."""
    rate_limited: bool = False
    """The last run failed because the service refused requests for a while."""
    watched_folder: Path | None = None
    """The folder whose local changes are being reported, if any."""
    last_change_at: datetime | None = None
    """When a local change was last noticed since the last run started;
    one noticed during the run makes another run follow it."""


class PeriodicScheduler:
    """Repeats single runs for the accounts it was asked to keep in sync."""

    def __init__(
        self,
        sync: SyncService,
        accounts: AccountLookup,
        *,
        schedule: Schedule,
        clock: Clock,
        watcher: LocalChangeWatcher | None = None,
        max_parallel: int | None = None,
    ) -> None:
        """``max_parallel``: scheduled runs at once; None for no limit."""
        if max_parallel is not None and max_parallel < 1:
            raise ValueError("max_parallel must be at least 1")
        self._sync = sync
        self._accounts = accounts
        self._schedule = schedule
        self._clock = clock
        self._watcher = watcher
        self._max_parallel = max_parallel
        self._entries: dict[AccountId, _Entry] = {}
        self._waiting: list[AccountId] = []
        """Accounts due, waiting for a free slot or for an overlapping run
        to end, in the order they became due."""
        self._turns_planned = False

    def enable(self, account: CloudAccount, *, wait_turn: bool = False) -> None:
        """Synchronize ``account`` now and then keep it synchronized.

        The first run is started right away, so a problem is reported to
        the caller instead of being hidden in a timer. With ``wait_turn``
        (accounts started with the application) it waits its turn like a
        scheduled run instead, and problems are only logged. Enabling an
        account that is already scheduled does nothing.

        Raises:
            ApplicationError: The first run could not be started (engine
                missing or too old, account already synchronizing); the
                account is then not scheduled.
        """
        if account.id in self._entries:
            return
        if wait_turn:
            entry = _Entry()
            self._entries[account.id] = entry
            self._update_watch(account, entry)
            self._wait_turn(account.id)
            self._plan_turns()  # perhaps a slot is free right now
            _log.info("Scheduled synchronization enabled for %s", account.id)
            return
        # Marked before starting: the provider reports statuses at once,
        # and a run can even fail before sync_now returns.
        entry = _Entry(running=True)
        self._entries[account.id] = entry
        try:
            self._sync.sync_now(account)
        except ApplicationError:
            del self._entries[account.id]
            raise
        self._update_watch(account, entry)
        _log.info("Scheduled synchronization enabled for %s", account.id)

    def disable(self, account_id: AccountId) -> None:
        """Stop planning runs for the account; a run in progress continues."""
        entry = self._entries.pop(account_id, None)
        if entry is None:
            return
        if account_id in self._waiting:
            self._waiting.remove(account_id)
        if entry.cancel is not None:
            entry.cancel()
        if entry.running:
            # No longer counted, although it runs on: a turn may be free.
            self._plan_turns()
        if entry.watched_folder is not None and self._watcher is not None:
            self._watcher.unwatch(account_id)
        _log.info("Scheduled synchronization disabled for %s", account_id)

    def disable_all(self) -> None:
        """Stop planning runs for every account, e.g. when quitting."""
        for account_id in list(self._entries):
            self.disable(account_id)

    def is_scheduled(self, account_id: AccountId) -> bool:
        return account_id in self._entries

    def scheduled(self) -> list[AccountId]:
        """The scheduled accounts, in the order they were enabled."""
        return list(self._entries)

    def next_run_at(self, account_id: AccountId) -> datetime | None:
        """When the account's next run is planned, if one is."""
        entry = self._entries.get(account_id)
        return entry.next_run_at if entry is not None else None

    def is_waiting_turn(self, account_id: AccountId) -> bool:
        """Whether the account is due but waits for a slot or another run."""
        return account_id in self._waiting

    def is_waiting_for_user(self, account_id: AccountId) -> bool:
        entry = self._entries.get(account_id)
        return entry is not None and entry.waiting_for_user

    def failures(self, account_id: AccountId) -> int:
        """How many runs of the account failed in a row."""
        entry = self._entries.get(account_id)
        return entry.failures if entry is not None else 0

    def is_watching(self, account_id: AccountId) -> bool:
        """Whether local changes of the account are being reported."""
        entry = self._entries.get(account_id)
        return entry is not None and entry.watched_folder is not None

    def last_change_at(self, account_id: AccountId) -> datetime | None:
        """When a local change of the account was last noticed, if ever."""
        entry = self._entries.get(account_id)
        return entry.last_change_at if entry is not None else None

    def on_local_change(
        self, account_id: AccountId, surely_by_user: bool = False
    ) -> None:
        """Send the account's local changes once they have stopped coming.

        During a run, only changes that cannot be the engine's own writes
        count (``surely_by_user``, or any for an engine that does not write
        locally); they are sent after the run. Right after a run, other
        changes are taken for the engine's. Ignored while the account waits
        for the user (a run would only ask the same question again).
        """
        entry = self._entries.get(account_id)
        if entry is None or entry.watched_folder is None or entry.waiting_for_user:
            return
        account = self._accounts(account_id)
        if account is None:
            self.disable(account_id)
            return
        policy = SchedulePolicy.for_account(account)
        now = self._clock()
        by_user = surely_by_user or not policy.engine_writes_locally
        if entry.running:
            if by_user:
                entry.last_change_at = now  # planned once the run ends
            return
        if (
            not by_user
            and entry.run_ended_at is not None
            and policy.is_engine_echo(changed_at=now, run_ended_at=entry.run_ended_at)
        ):
            return
        entry.last_change_at = now
        self._plan_change_run(account_id, entry, policy, now)

    def _plan_change_run(
        self,
        account_id: AccountId,
        entry: _Entry,
        policy: SchedulePolicy,
        now: datetime,
    ) -> None:
        if entry.last_change_at is None:
            return
        due = max(
            now,
            policy.change_run(
                last_change_at=entry.last_change_at,
                regular_run_at=entry.regular_run_at,
            ),
        )
        self._cancel_timer(entry)
        entry.next_run_at = due
        entry.cancel = self._schedule(
            (due - now).total_seconds(), lambda: self._fire(account_id)
        )
        _log.debug("Local change of %s: run planned at %s", account_id, due)

    def on_status(self, status: SyncStatus) -> None:
        """Follow the account's runs: plan the next one when one ends.

        Runs started by the user count too: a manual "Sync Now" moves the
        next scheduled run to one interval after it. The end of any run,
        of any account, may give a waiting account its turn.
        """
        if not status.is_active and self._waiting:
            self._plan_turns()
        entry = self._entries.get(status.account_id)
        if entry is None:
            return
        if status.is_active:
            if not entry.running:
                entry.running = True
                entry.last_change_at = None  # the run sends them
                self._cancel_timer(entry)
                self._stop_waiting(status.account_id)
            return
        if not entry.running:
            return
        entry.running = False
        entry.run_ended_at = self._clock()
        entry.failures = entry.failures + 1 if status.state is SyncState.ERROR else 0
        entry.offline = status.state is SyncState.ERROR and status.offline
        entry.rate_limited = status.state is SyncState.ERROR and status.rate_limited
        if needs_the_user(status):
            # Retrying would only repeat the question; a successful run
            # (after the user signed in or confirmed) resumes the schedule.
            entry.waiting_for_user = True
            _log.info("Scheduled runs of %s wait for the user", status.account_id)
            return
        entry.waiting_for_user = False
        self._plan(status.account_id, entry)
        if entry.last_change_at is not None and status.account_id in self._entries:
            # Changed by the user while it ran: send that too, soon.
            account = self._accounts(status.account_id)
            if account is not None:
                self._plan_change_run(
                    status.account_id,
                    entry,
                    SchedulePolicy.for_account(account),
                    self._clock(),
                )

    def on_network_available(self) -> None:
        """The computer is online again: retry soon the runs it stopped.

        Without this a retry would wait out its backoff (up to the policy's
        longest delay) although the network is back. The failures in a row
        are kept: if the service still cannot be reached, the waits go on
        growing.
        """
        now = self._clock()
        for account_id, entry in list(self._entries.items()):
            if entry.running or entry.waiting_for_user or not entry.offline:
                continue
            _log.info("Network is back: retrying %s soon", account_id)
            self._cancel_timer(entry)
            entry.next_run_at = now + timedelta(seconds=NETWORK_SETTLE_SECONDS)
            entry.cancel = self._schedule(
                NETWORK_SETTLE_SECONDS, partial(self._fire, account_id)
            )

    def _plan(self, account_id: AccountId, entry: _Entry) -> None:
        account = self._accounts(account_id)
        if account is None:
            self.disable(account_id)
            return
        # A changed direction may start or stop the watching; a folder that
        # could not be watched before is tried again.
        self._update_watch(account, entry)
        now = self._clock()
        due = SchedulePolicy.for_account(account).next_run(
            now=now, last_run_at=now, failures=entry.failures
        )
        if entry.rate_limited:
            # Asking again soon only prolongs the limit; even an interval
            # shorter than this waits.
            due = max(due, now + timedelta(seconds=RATE_LIMITED_RETRY_SECONDS))
        if entry.failures:
            _log.info(
                "%s failed %d time(s) in a row; trying again in %d s",
                account_id,
                entry.failures,
                (due - now).total_seconds(),
            )
        self._cancel_timer(entry)
        entry.regular_run_at = due
        entry.next_run_at = due
        entry.cancel = self._schedule(
            (due - now).total_seconds(), lambda: self._fire(account_id)
        )

    def _fire(self, account_id: AccountId) -> None:
        entry = self._entries.get(account_id)
        if entry is None:
            return
        self._cancel_timer(entry)  # a retry planned while it waited
        account = self._accounts(account_id)
        if account is None:
            # Removed since: never synchronize it again.
            self.disable(account_id)
            return
        if not self._has_free_slot():
            self._wait_turn(account_id)
            return
        self._stop_waiting(account_id)
        entry.running = True  # before starting, as in enable()
        entry.last_change_at = None  # this run sends them
        try:
            self._sync.sync_now(account)
        except SyncAlreadyRunningError:
            # Started by the user meanwhile; its end plans the next run.
            return
        except ApplicationError as error:
            entry.running = False
            entry.failures += 1
            _log.warning("Scheduled run of %s did not start: %s", account_id, error)
            if isinstance(error, OverlappingSyncError):
                # Also as soon as the run in its way ends, if before the retry.
                self._wait_turn(account_id)
            self._plan(account_id, entry)

    def _has_free_slot(self) -> bool:
        if self._max_parallel is None:
            return True
        running = sum(1 for entry in self._entries.values() if entry.running)
        return running < self._max_parallel

    def _wait_turn(self, account_id: AccountId) -> None:
        """Queue the account; its turn comes when a run ends (not sooner:
        trying again before anything changed would only be refused again)."""
        if account_id not in self._waiting:
            self._waiting.append(account_id)
            _log.info("%s waits its turn to synchronize", account_id)

    def _stop_waiting(self, account_id: AccountId) -> None:
        if account_id in self._waiting:
            self._waiting.remove(account_id)

    def _plan_turns(self) -> None:
        """Give waiting accounts their turn, from the event loop.

        Not from inside the status report of the run that just ended: the
        engine that reports is still finishing its own bookkeeping.
        """
        if self._turns_planned or not self._waiting:
            return
        self._turns_planned = True
        self._schedule(0, self._give_turns)

    def _give_turns(self) -> None:
        self._turns_planned = False
        for account_id in list(self._waiting):
            if not self._has_free_slot():
                return
            if account_id in self._waiting and account_id in self._entries:
                # Starts it, or puts it back (refused again).
                self._waiting.remove(account_id)
                self._fire(account_id)

    def _update_watch(self, account: CloudAccount, entry: _Entry) -> None:
        """Watch the account's folder exactly when its policy asks for it."""
        if self._watcher is None:
            return
        wanted = (
            account.sync_target.local_path
            if SchedulePolicy.for_account(account).watch_local_changes
            else None
        )
        if wanted == entry.watched_folder:
            return
        if wanted is None:
            self._watcher.unwatch(account.id)
            entry.watched_folder = None
            entry.last_change_at = None
            return
        if self._watcher.watch(account.id, wanted):
            entry.watched_folder = wanted
        else:
            # Synchronized at its interval only, until watching works.
            entry.watched_folder = None

    @staticmethod
    def _cancel_timer(entry: _Entry) -> None:
        if entry.cancel is not None:
            entry.cancel()
            entry.cancel = None
            entry.next_run_at = None
