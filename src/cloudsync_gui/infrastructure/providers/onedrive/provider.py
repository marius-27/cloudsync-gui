"""The OneDrive implementation of the CloudProvider contract (Adapter Pattern)."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.contracts import (
    BrowsingProvider,
    CancelCheck,
    CancelListing,
    CancelPreview,
    CompatibilityCallback,
    CompatibilityCheckingProvider,
    FolderListCallback,
    ForcingProvider,
    PreviewCallback,
    PreviewingProvider,
    ReconcilingProvider,
    StorageCallback,
    StorageReportingProvider,
)
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    CompatibilityFailure,
    CompatibilityReport,
    EngineInfo,
    PreviewFailure,
    ProviderType,
    RetryPolicy,
    StorageResult,
    StorageUsage,
    SyncConflict,
    SyncDirection,
    SyncState,
    SyncStatus,
    TransferProgress,
    needs_the_user,
    paths_overlap,
)
from cloudsync_gui.infrastructure.background import Background, in_thread
from cloudsync_gui.infrastructure.locations import (
    private_data_roots,
    touches_private_data,
)
from cloudsync_gui.infrastructure.locks import Lock, try_lock
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputLine,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)
from cloudsync_gui.infrastructure.processes.orphans import Terminator, ask_to_stop
from cloudsync_gui.infrastructure.providers.onedrive.commands import (
    OneDriveCommandBuilder,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    DATABASE_FILE_NAME,
    OneDriveConfig,
    OneDriveConfigStore,
)
from cloudsync_gui.infrastructure.providers.onedrive.database import (
    DAMAGED_SUFFIX,
    DatabaseHealth,
    check_database,
    set_aside,
)
from cloudsync_gui.infrastructure.providers.onedrive.detection import (
    ClientDetection,
    detect_onedrive_client,
)
from cloudsync_gui.infrastructure.providers.onedrive.instances import (
    InstanceFinder,
    running_instances,
    sync_dir_of,
)
from cloudsync_gui.infrastructure.providers.onedrive.names import (
    onedrive_compatibility,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    DryRunReader,
    OneDriveEvent,
    TransferCounter,
    classify_line,
    free_space,
    is_authentication_failure,
    is_big_delete,
    is_database_damaged,
    is_network_failure,
    is_network_restored,
    is_resync_request,
    is_throttled,
    parse_quota,
    safe_backup,
    unsupported_item_notice,
)
from cloudsync_gui.infrastructure.providers.onedrive.remote_folders import (
    list_known_folders,
)
from cloudsync_gui.infrastructure.providers.statuses import (
    ConflictListener,
    DryRunProblems,
    ProgressListener,
    StatusBook,
    StatusListener,
)
from cloudsync_gui.infrastructure.timers import Cancel, Scheduler, qt_schedule

LOCK_FILE_NAME = ".cloudsync.lock"
"""Held in the account's configuration directory while its client runs."""

STOP_GRACE_PERIOD = 30.0
"""Seconds the client gets to stop by itself. On SIGTERM it abandons the
transfer in progress cleanly and saves its database ("… due to application
exit request" in v2.5.12); only after this is it killed."""

_log = logging.getLogger(__name__)

QUIET_PERIOD = 10.0
"""Seconds without transfers after which changes between monitor cycles
count as synchronized (the client reports no end for them)."""

RESYNC_REQUIRED = (
    "OneDrive needs a full resynchronization of this account (its settings or "
    "its local database changed). It is never started automatically and must "
    "be confirmed first; this will be possible in a later version."
)

FIRST_TWO_WAY_REQUIRED = (
    "The first two-way synchronization of this account merges this computer's "
    "folder with OneDrive: every file found on only one side is copied to the "
    "other. It starts only once you have confirmed it."
)

SELECTION_CHANGED = (
    "The folders chosen for this account changed. OneDrive needs a full "
    "comparison of this computer's folder with OneDrive before it synchronizes "
    "again; it starts only once you have confirmed it. Folders no longer chosen "
    "stay on this computer and are no longer synchronized."
)

RECORD_LOST = (
    "The OneDrive client's record of what was already synchronized for this "
    "account is missing. Without it, a two-way synchronization merges this "
    "computer's folder with OneDrive again, as the first one did: files "
    "deleted on one side since then come back. It starts only once you have "
    "confirmed it."
)

RECORD_DAMAGED = (
    "The OneDrive client's record of what was already synchronized for this "
    "account was damaged. It was set aside as {name}"
    + DAMAGED_SUFFIX
    + ", and nothing was deleted."
)

RECORD_DAMAGED_TWO_WAY = (
    RECORD_DAMAGED
    + " The next two-way synchronization merges this computer's folder with "
    "OneDrive again, as the first one did: files deleted on one side since "
    "then come back. It starts only once you have confirmed it."
)

RECORD_REBUILT = RECORD_DAMAGED + " This run rebuilds it."

RECORD_NOT_SET_ASIDE = (
    "The OneDrive client's record of what was already synchronized for this "
    "account is damaged, and could not be set aside: {error}"
)

DELETION_LIMIT_REACHED = (
    "OneDrive stopped without deleting anything online: a folder removed from "
    "this computer holds more items than this account's deletion limit, and "
    "they would have been deleted from OneDrive as well. This protects against "
    "a folder that was deleted or not mounted by mistake. Check the folder "
    "before synchronizing again."
)

_REPORTED_ONLINE_OR_NOT = (SyncState.STARTING, SyncState.IDLE, SyncState.SYNCING)
"""States in which a running client's reachability is shown."""

type CommandChoice = Callable[[OneDriveCommandBuilder, Path], ProcessSpec]
"""Which client command a run uses: continuous monitor or a single sync."""


def _monitor(builder: OneDriveCommandBuilder, config_dir: Path) -> ProcessSpec:
    return builder.monitor(config_dir)


SIGN_IN_EXPIRED = (
    "The sign-in of this account has expired or was revoked. Sign in again."
)

OFFLINE = "OneDrive could not be reached. Check the internet connection."

LEFT_RUNNING = (
    "A OneDrive client (process {pid}) was still working on this account, left "
    "running when CloudSync GUI ended unexpectedly. It was asked to stop, so "
    "synchronization can run again shortly."
)

RESTARTING = "It is started again automatically."
"""Added to the error of a continuous client that ended unexpectedly. The
wait is only logged: a message that stays the same from one failure to the
next is notified once, not after every attempt."""

TOKEN_FILE_NAME = "refresh_token"
"""Written by the client into the config directory after a successful login."""

type Detector = Callable[[], ClientDetection]
type Clock = Callable[[], datetime]


@dataclass(frozen=True, slots=True)
class _Refusal:
    """Why a run (or its preview) cannot start."""

    message: str
    sign_in_required: bool = False
    reconciliation_required: bool = False
    retry: bool = True
    """False: starting again by itself would only meet the same problem."""


@dataclass(frozen=True, slots=True)
class _Prepared:
    """A run that may start."""

    executable: Path
    config_dir: Path
    resync: bool
    """The chosen folders changed: only a confirmed ``--resync`` may run."""
    rules_signature: str


@dataclass(frozen=True, slots=True)
class _Damage:
    """What a run that met a damaged database leaves for the user."""

    message: str
    set_aside: bool
    """False: the damaged database could not be moved and still blocks."""
    reconciliation_required: bool


def utc_now() -> datetime:
    """The current time, timezone-aware as the domain requires."""
    return datetime.now(UTC)


class OneDriveProvider(
    ReconcilingProvider,
    PreviewingProvider,
    ForcingProvider,
    BrowsingProvider,
    CompatibilityCheckingProvider,
    StorageReportingProvider,
):
    """Runs one ``onedrive --monitor`` process per account.

    Translates the generic CloudProvider calls into configuration files and
    client commands, and keeps a SyncStatus for every account it handles.

    A two-way account's first synchronization merges both sides. It runs
    only through :meth:`reconcile`, once the user has confirmed it (FR-07);
    until it has completed, other runs report ``reconciliation_required``.
    """

    def __init__(
        self,
        runner: ProcessRunner,
        config_store: OneDriveConfigStore,
        *,
        detect: Detector = detect_onedrive_client,
        clock: Clock = utc_now,
        on_status_changed: StatusListener | None = None,
        on_conflicts: ConflictListener | None = None,
        on_progress: ProgressListener | None = None,
        protected_folders: Sequence[Path] | None = None,
        schedule: Scheduler = qt_schedule,
        stop_grace_period: float = STOP_GRACE_PERIOD,
        find_instances: InstanceFinder = running_instances,
        background: Background = in_thread,
        restart_policy: RetryPolicy | None = None,
        terminate: Terminator = ask_to_stop,
    ) -> None:
        self._runner = runner
        self._restart_policy = restart_policy or RetryPolicy()
        self._terminate = terminate
        self._background = background
        self._find_instances = find_instances
        self._locks: dict[AccountId, Lock] = {}
        self._stop_grace_period = stop_grace_period
        self._schedule = schedule
        self._protected_folders = (
            tuple(protected_folders)
            if protected_folders is not None
            else private_data_roots()
        )
        self._config_store = config_store
        self._detect = detect
        self._clock = clock
        self._book = StatusBook(on_status_changed)
        self._on_conflicts = on_conflicts
        self._on_progress = on_progress
        self._free_space: dict[AccountId, int] = {}
        """Free space each account's latest run reported when it started."""
        self._transfers: dict[AccountId, TransferCounter] = {}
        """What each running client reported doing in its current cycle."""
        self._detection: ClientDetection | None = None
        self._processes: dict[AccountId, ProcessHandle] = {}
        self._sign_in_lost: set[AccountId] = set()
        self._unreachable: set[AccountId] = set()
        """Accounts whose client said, during this run, it could not reach
        OneDrive."""
        self._resync_requested: set[AccountId] = set()
        self._database_damaged: set[AccountId] = set()
        """Accounts whose client said, during this run, its database is
        damaged (D36)."""
        self._stopped_at_limit: set[AccountId] = set()
        """Accounts whose client refused to delete above the limit."""
        self._in_cycle: set[AccountId] = set()
        """Accounts in a monitor cycle the client reports the end of."""
        self._reconciling: dict[AccountId, Path] = {}
        """Accounts running their confirmed first two-way synchronization,
        with the folder it is made for."""
        self._resyncing: set[AccountId] = set()
        """Accounts running a confirmed full comparison (``--resync``)."""
        self._applying: dict[AccountId, str] = {}
        """The rules each running client was started with (their signature),
        recorded as applied once it has run without asking for a resync."""
        self._quiet_timers: dict[AccountId, Cancel] = {}
        """For activity between cycles, which has no end message."""
        self._supervised: dict[AccountId, CloudAccount] = {}
        """Accounts kept in sync continuously (``--monitor``): a client that
        ends without being asked to is started again."""
        self._restart_failures: dict[AccountId, int] = {}
        """Unexpected ends in a row of each supervised client; 0 once one of
        its cycles completes."""
        self._restart_timers: dict[AccountId, Cancel] = {}

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.ONEDRIVE

    def check_engine(self) -> EngineInfo:
        return self._detection_result().info

    def refresh_engine(self) -> EngineInfo:
        """Detect the client again, e.g. after the user has installed it."""
        self._detection = None
        return self.check_engine()

    def get_status(self, account: CloudAccount) -> SyncStatus:
        return self._book.get(account.id)

    def start_sync(self, account: CloudAccount) -> None:
        """Write the account's configuration and start ``onedrive --monitor``.

        Problems found before the client is started (no client, not signed
        in, a configuration change that needs a resync) put the account into
        the error state with an explanation instead of starting anything.

        The account is then kept running: if the client ends unexpectedly
        (it crashed, or was killed), it is started again after a wait that
        grows with each failure in a row, until the user stops it or a
        problem needs the user (FR-04, D36).
        """
        self._stop_supervising(account.id)  # a start counts failures from zero
        self._supervised[account.id] = account
        self._run(account, _monitor)

    def sync_now(self, account: CloudAccount) -> None:
        """Run ``onedrive --sync`` once: one full synchronization, then exit.

        The same checks as for :meth:`start_sync` come first. When the run
        ends without error the account is stopped again, with the time of
        this synchronization as its last one.
        """
        self._stop_supervising(account.id)
        self._run(account, lambda builder, confdir: builder.sync_once(confdir))

    def reconcile(self, account: CloudAccount) -> None:
        """Run the confirmed first two-way synchronization: ``--sync`` once.

        Nothing is deleted on either side (the client has no record of
        earlier files yet). Where the same file differs, the OneDrive
        version is kept and the local one is preserved beside it as
        ``name-computer-safeBackup-1.ext`` (the client's ``safeBackup``).
        Once it completes, regular runs and the monitor may follow.
        """
        self._stop_supervising(account.id)
        self._run(
            account,
            lambda builder, confdir: builder.sync_once(confdir),
            reconcile=True,
        )

    def sync_past_deletion_limit(self, account: CloudAccount) -> None:
        """Run ``onedrive --sync --force`` once (D23), confirmed by the user.

        The client then carries out the deletions above
        ``classify_as_big_delete`` that stopped the last run. Items deleted
        online go to the OneDrive recycle bin, local ones to the desktop's
        trash (D24). A continuous account is started again afterwards by
        the application, without ``--force``.
        """
        self._stop_supervising(account.id)
        self._run(
            account,
            lambda builder, confdir: builder.sync_once(confdir, force=True),
        )

    def fetch_storage(self, account: CloudAccount, on_result: StorageCallback) -> None:
        """The account's storage figures (``--display-quota``), without blocking.

        The client refuses a second process on an account while one runs (its
        database is locked), so meanwhile only the free space the run reported
        when it started is given.
        """
        if account.id in self._processes:
            free = self._free_space.get(account.id)
            on_result(
                StorageResult(StorageUsage(free=free))
                if free is not None
                else StorageResult(
                    None, "OneDrive reports its storage when a run starts."
                )
            )
            return
        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            on_result(
                StorageResult(None, "The OneDrive client is missing or unsupported.")
            )
            return
        config_dir = self._config_store.config_dir(account.id)
        if not (config_dir / TOKEN_FILE_NAME).exists():
            on_result(
                StorageResult(
                    None, "This account is not signed in yet.", sign_in_required=True
                )
            )
            return
        stdout: list[str] = []

        def collect(line: OutputLine) -> None:
            stdout.append(line.text)

        def finished(result: ProcessResult) -> None:
            if any(map(is_authentication_failure, stdout)):
                on_result(StorageResult(None, SIGN_IN_EXPIRED, sign_in_required=True))
                return
            try:
                on_result(StorageResult(parse_quota("\n".join(stdout))))
            except ValueError as error:
                details = result.error_output[-1] if result.error_output else ""
                on_result(StorageResult(None, f"{error} {details}".strip()))

        spec = OneDriveCommandBuilder(detection.executable).display_quota(config_dir)
        self._runner.start(spec, on_output=collect, on_finished=finished)

    def list_folders(
        self,
        account: CloudAccount,
        folder: PurePosixPath | None,
        on_done: FolderListCallback,
    ) -> CancelListing:
        """The OneDrive folders the client's database knows (D27).

        Read-only and quick, so ``on_done`` is called before this returns.
        """
        database = self._config_store.config_dir(account.id) / DATABASE_FILE_NAME
        on_done(list_known_folders(database, folder))
        return lambda: None

    def check_compatibility(
        self, account: CloudAccount, on_done: CompatibilityCallback
    ) -> CancelCheck:
        """Look for local names the client would not upload (D31).

        Reads the chosen folders of the local folder on another thread; the
        client is not needed. Online items the client cannot download
        (OneNote notebooks, the Personal Vault) cannot be listed this way:
        they are only reported from the client's own messages during runs.
        """
        target = account.sync_target
        cancelled = False

        def work() -> object:
            try:
                return onedrive_compatibility(
                    target.local_path, target.selection, cancelled=lambda: cancelled
                )
            except OSError as error:
                return CompatibilityFailure(f"Could not read the local folder: {error}")

        def done(result: object) -> None:
            if cancelled or result is None:
                return
            assert isinstance(result, CompatibilityReport | CompatibilityFailure)
            on_done(result)

        _log.info("Checking OneDrive compatibility for %s", account.id)
        self._background(work, done)

        def cancel() -> None:
            nonlocal cancelled
            cancelled = True

        return cancel

    def preview(self, account: CloudAccount, on_done: PreviewCallback) -> CancelPreview:
        """Dry-run the next run (``--sync --dry-run``): what it would change.

        For a two-way account whose first run is still to be confirmed,
        that first run is previewed. The same checks as for a real run come
        first, and the account's lock is held meanwhile; the client works on
        a copy of its database, and the status is left alone.
        """
        prepared = self._prepare(account, reconcile=True)
        if isinstance(prepared, _Refusal):
            on_done(
                PreviewFailure(
                    prepared.message, sign_in_required=prepared.sign_in_required
                )
            )
            return lambda: None
        claimed = self._claim(account, prepared.config_dir)
        if isinstance(claimed, _Refusal):
            on_done(PreviewFailure(claimed.message))
            return lambda: None
        settled = self._settle_database(account, prepared.config_dir, reconcile=True)
        if isinstance(settled, _Refusal):
            claimed.release()
            on_done(PreviewFailure(settled.message))
            return lambda: None

        reader = DryRunReader()
        seen = DryRunProblems(
            reader.feed, is_authentication_failure, is_network_failure
        )
        cancelled = False

        def finished(result: ProcessResult) -> None:
            claimed.release()
            if cancelled:
                return
            if result.succeeded:
                on_done(reader.result())
                return
            if seen.sign_in_lost:
                on_done(PreviewFailure(SIGN_IN_EXPIRED, sign_in_required=True))
            elif seen.offline:
                on_done(PreviewFailure(OFFLINE, offline=True))
            else:
                details = result.error_output[-1] if result.error_output else ""
                on_done(
                    PreviewFailure(f"The dry run did not complete. {details}".strip())
                )

        _log.info("Previewing OneDrive for %s", account.id)
        handle = self._runner.start(
            OneDriveCommandBuilder(prepared.executable).sync_once(
                prepared.config_dir, dry_run=True, resync=prepared.resync
            ),
            on_output=lambda line: seen.feed(line.text),
            on_finished=finished,
        )

        def cancel() -> None:
            nonlocal cancelled
            cancelled = True
            handle.stop(grace_period=self._stop_grace_period)

        return cancel

    def _run(
        self, account: CloudAccount, command: CommandChoice, *, reconcile: bool = False
    ) -> None:
        status = self.get_status(account)
        if status.is_active:
            return
        self._book.set(
            replace(status.transition_to(SyncState.STARTING), warning_message=None)
        )
        # A run that failed may have left counts behind: they are not this run's.
        self._transfers.pop(account.id, None)

        prepared = self._prepare(account, reconcile=reconcile)
        if isinstance(prepared, _Refusal):
            self._refuse(account, prepared)
            return
        lock = self._claim(account, prepared.config_dir)
        if isinstance(lock, _Refusal):
            self._refuse(account, lock)
            return
        settled = self._settle_database(
            account, prepared.config_dir, reconcile=reconcile
        )
        if isinstance(settled, _Refusal):
            lock.release()
            self._refuse(account, settled)
            return
        if settled:
            self._book.set(
                replace(
                    self.get_status(account),
                    warning_message=RECORD_REBUILT.format(name=DATABASE_FILE_NAME),
                )
            )
        self._locks[account.id] = lock

        target = account.sync_target
        builder = OneDriveCommandBuilder(prepared.executable)
        if prepared.resync:
            # Only reached for the confirmed full comparison (D28).
            spec = builder.sync_once(prepared.config_dir, resync=True)
            self._resyncing.add(account.id)
        else:
            spec = command(builder, prepared.config_dir)
            self._resyncing.discard(account.id)
        self._applying[account.id] = prepared.rules_signature
        self._sign_in_lost.discard(account.id)
        self._unreachable.discard(account.id)
        self._resync_requested.discard(account.id)
        self._database_damaged.discard(account.id)
        self._stopped_at_limit.discard(account.id)
        if reconcile and target.direction is SyncDirection.BIDIRECTIONAL:
            self._reconciling[account.id] = target.local_path
        self._processes[account.id] = self._runner.start(
            spec,
            on_output=lambda line: self._on_output(account.id, line),
            on_finished=lambda result: self._on_finished(account.id, result),
        )

    def _refuse(self, account: CloudAccount, refusal: _Refusal) -> None:
        self._book.fail(
            account.id,
            refusal.message,
            sign_in_required=refusal.sign_in_required,
            reconciliation_required=refusal.reconciliation_required,
        )
        if refusal.retry:
            self._plan_restart(account.id)
        else:
            self._stop_supervising(account.id)

    def _plan_restart(self, account_id: AccountId) -> None:
        """Start a supervised client again later, if the failure allows it."""
        account = self._supervised.get(account_id)
        status = self._book.get(account_id)
        if account is None or status.state is not SyncState.ERROR:
            return
        if needs_the_user(status) or status.deletion_limit_exceeded:
            # Starting again would only repeat the question.
            self._stop_supervising(account_id)
            return
        failures = self._restart_failures.get(account_id, 0) + 1
        self._restart_failures[account_id] = failures
        delay = self._restart_policy.delay_after(failures)
        _log.warning(
            "OneDrive for %s failed (%d in a row); starting it again in %d s",
            account_id,
            failures,
            delay,
        )
        self._book.set(
            replace(
                status,
                error_message=f"{status.error_message} {RESTARTING}",
                restart_pending=True,
            )
        )
        self._cancel_restart(account_id)
        self._restart_timers[account_id] = self._schedule(
            delay, lambda: self._restart(account_id)
        )

    def _restart(self, account_id: AccountId) -> None:
        self._restart_timers.pop(account_id, None)
        account = self._supervised.get(account_id)
        if account is None or not self._book.get(account_id).restart_pending:
            return  # stopped or started by the user meanwhile
        _log.info("Starting OneDrive for %s again", account_id)
        self._run(account, _monitor)

    def _cancel_restart(self, account_id: AccountId) -> None:
        cancel = self._restart_timers.pop(account_id, None)
        if cancel is not None:
            cancel()

    def _stop_supervising(self, account_id: AccountId) -> bool:
        """Forget that the account is kept running; whether it was."""
        self._cancel_restart(account_id)
        self._restart_failures.pop(account_id, None)
        return self._supervised.pop(account_id, None) is not None

    def _prepare(
        self, account: CloudAccount, *, reconcile: bool
    ) -> _Prepared | _Refusal:
        """Check everything a run needs and write its configuration.

        Returns what the run needs, or why nothing may run. ``reconcile``
        allows the confirmed first two-way run, and the confirmed full
        comparison after the chosen folders changed (D28).
        """
        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            return _Refusal("The OneDrive client is missing or unsupported.")

        # Checked again here, not only in the wizard: the accounts file can
        # be edited by hand.
        if touches_private_data(
            account.sync_target.local_path, self._protected_folders
        ):
            return _Refusal(
                "The local folder holds or is inside private settings and "
                "sign-in data, which must never be uploaded."
            )

        try:
            written = self._config_store.write(
                account.id, OneDriveConfig.for_account(account)
            )
        except (OSError, ValueError) as error:
            return _Refusal(f"Could not write the configuration: {error}")

        if written.resync_required:
            return _Refusal(RESYNC_REQUIRED)
        if not (written.config_dir / TOKEN_FILE_NAME).exists():
            # Starting the client now would make it wait for an interactive
            # login on a terminal the user cannot see.
            return _Refusal("This account is not signed in yet.", sign_in_required=True)

        target = account.sync_target
        if target.direction is not SyncDirection.BIDIRECTIONAL:
            # After a one-way period both sides differ again: merging them
            # must be confirmed anew.
            self._config_store.forget_two_way(account.id)
        elif not reconcile and not self._config_store.is_two_way_ready(
            account.id, target.local_path
        ):
            return _Refusal(FIRST_TWO_WAY_REQUIRED, reconciliation_required=True)
        if written.selection_changed and not reconcile:
            return _Refusal(SELECTION_CHANGED, reconciliation_required=True)
        return _Prepared(
            detection.executable,
            written.config_dir,
            resync=written.selection_changed,
            rules_signature=written.rules_signature,
        )

    def _settle_database(
        self, account: CloudAccount, config_dir: Path, *, reconcile: bool
    ) -> _Refusal | bool:
        """Check the client's database before a run, with the lock held (D36).

        A damaged database is set aside, and then counts as missing. A
        two-way account whose database is missing has lost its record of
        earlier runs: its next run merges both sides again, so it must be
        confirmed like a first one. Returns why nothing may run, or whether
        a damaged database was set aside for this run to rebuild.
        """
        database = config_dir / DATABASE_FILE_NAME
        health = check_database(database)
        damaged = health is DatabaseHealth.DAMAGED
        if damaged:
            try:
                set_aside(database)
            except OSError as error:
                return _Refusal(RECORD_NOT_SET_ASIDE.format(error=error), retry=False)
        elif health is not DatabaseHealth.ABSENT:
            return False
        try:
            merged_before = self._config_store.forget_two_way(account.id)
        except OSError as error:
            return _Refusal(f"Could not update the account's settings: {error}")
        if not merged_before or reconcile:
            # Never merged yet (or one-way), or this run is the confirmed merge.
            return damaged
        message = (
            RECORD_DAMAGED_TWO_WAY.format(name=DATABASE_FILE_NAME)
            if damaged
            else RECORD_LOST
        )
        return _Refusal(message, reconciliation_required=True)

    def _claim(self, account: CloudAccount, config_dir: Path) -> Lock | _Refusal:
        """Take the account's lock, unless another client works on it.

        Other clients are looked for while holding the lock: one working on
        the account's own settings then cannot belong to a living window of
        this application. It was left running by one that ended
        unexpectedly, and is asked to stop (D36).
        """
        try:
            lock = try_lock(config_dir / LOCK_FILE_NAME)
        except OSError as error:
            return _Refusal(f"Could not lock the account: {error}")
        if lock is None:
            return _Refusal(
                "This account is being synchronized by another CloudSync GUI window."
            )
        conflict = self._conflict(account, config_dir)
        if conflict is not None:
            lock.release()
            return _Refusal(conflict)
        return lock

    def stop_sync(self, account: CloudAccount) -> None:
        handle = self._processes.get(account.id)
        status = self.get_status(account)
        if self._stop_supervising(account.id) and status.restart_pending:
            # It was waiting to be started again: it no longer is.
            self._book.set(
                SyncStatus(
                    account_id=account.id,
                    last_sync_at=status.last_sync_at,
                    last_transfers=status.last_transfers,
                )
            )
            return
        if handle is None or not status.can_transition_to(SyncState.STOPPING):
            return
        self._book.set(status.transition_to(SyncState.STOPPING))
        _log.info("Stopping OneDrive for %s", account.id)
        handle.stop(grace_period=self._stop_grace_period)

    def _on_output(self, account_id: AccountId, line: OutputLine) -> None:
        """Follow the client's progress messages to keep the status current."""
        if is_authentication_failure(line.text):
            # Remembered: the client may print more lines before it exits.
            self._sign_in_lost.add(account_id)
        if is_resync_request(line.text):
            self._resync_requested.add(account_id)
        if is_database_damaged(line.text):
            self._database_damaged.add(account_id)
        if is_big_delete(line.text):
            self._stopped_at_limit.add(account_id)
        self._report_conflict(account_id, line.text)
        free = free_space(line.text)
        if free is not None:
            self._free_space[account_id] = free
        counter = self._transfers.setdefault(account_id, TransferCounter())
        if counter.feed(line.text) and self._on_progress is not None:
            # The client reports no sizes: only how many items are done.
            self._on_progress(account_id, TransferProgress(files_done=counter.done))
        event = classify_line(line.text)
        status = self._book.find(account_id)
        notice = unsupported_item_notice(line.text)
        if status is not None and notice is not None and status.warning_message is None:
            status = replace(
                status,
                warning_message=(
                    f"OneDrive did not synchronize an item: {notice}. "
                    "Other items may also have been skipped."
                ),
            )
            self._book.set(status)
        if status is not None:
            status = self._follow_reachability(account_id, status, line.text)
        if event is None or status is None:
            return

        if event is OneDriveEvent.SYNC_STARTED:
            self._in_cycle.add(account_id)
            self._cancel_quiet_timer(account_id)
            if status.can_transition_to(SyncState.SYNCING):
                self._book.set(status.transition_to(SyncState.SYNCING))
        elif event is OneDriveEvent.SYNC_COMPLETED:
            self._restart_failures.pop(account_id, None)  # it works again
            self._in_cycle.discard(account_id)
            self._cancel_quiet_timer(account_id)
            if status.state is SyncState.SYNCING:
                self._book.set(self._finished_cycle(account_id, status))
            elif status.state is SyncState.STARTING:
                # The start message can be missed; the completion still counts.
                syncing = status.transition_to(SyncState.SYNCING)
                self._book.set(self._finished_cycle(account_id, syncing))
        elif event is OneDriveEvent.ACTIVITY:
            if status.state in (SyncState.IDLE, SyncState.STARTING):
                self._book.set(status.transition_to(SyncState.SYNCING))
            if account_id not in self._in_cycle:
                self._restart_quiet_timer(account_id)

    def _conflict(self, account: CloudAccount, config_dir: Path) -> str | None:
        """Why another running client makes starting one unsafe, if it does."""
        try:
            instances = self._find_instances()
        except OSError as error:
            _log.warning("Could not list running OneDrive clients: %s", error)
            return None
        own = config_dir.resolve()
        for instance in instances:
            if instance.config_dir.resolve() == own:
                self._terminate(instance.pid)
                return LEFT_RUNNING.format(pid=instance.pid)
        folder = account.sync_target.local_path.resolve()
        for instance in instances:
            try:
                other = sync_dir_of(instance.config_dir).resolve()
            except OSError:
                continue
            if paths_overlap(folder, other):
                return (
                    f"Another OneDrive client (process {instance.pid}, settings in "
                    f"{instance.config_dir}) synchronizes {other}, which overlaps "
                    "this account's folder. Two clients on the same files can "
                    "delete or overwrite each other's changes."
                )
        return None

    def _report_conflict(self, account_id: AccountId, text: str) -> None:
        """Pass on a version the client set aside, as soon as it says so."""
        backup = safe_backup(text)
        if backup is None:
            return
        path, copy = _relative(backup.path), _relative(backup.backup)
        if path is None or copy is None:
            _log.warning("Unexpected path in a OneDrive backup message: %s", text)
            return
        _log.warning(
            "OneDrive kept this computer's version of %s as %s for %s",
            path,
            copy,
            account_id,
        )
        if self._on_conflicts is None:
            return
        self._on_conflicts(
            (
                SyncConflict(
                    account_id=account_id,
                    path=path,
                    detected_at=self._clock(),
                    local_copy=copy,
                    online_copy=path if backup.online_at_path else None,
                ),
            )
        )

    def _restart_quiet_timer(self, account_id: AccountId) -> None:
        """Count the account as up to date once it has been quiet a while."""
        self._cancel_quiet_timer(account_id)

        def quiet() -> None:
            self._quiet_timers.pop(account_id, None)
            status = self._book.find(account_id)
            if (
                status is not None
                and status.state is SyncState.SYNCING
                and account_id not in self._in_cycle
            ):
                self._book.set(self._finished_cycle(account_id, status))

        self._quiet_timers[account_id] = self._schedule(QUIET_PERIOD, quiet)

    def _finished_cycle(self, account_id: AccountId, status: SyncStatus) -> SyncStatus:
        """``status`` after a completed cycle, with what the cycle did."""
        counter = self._transfers.get(account_id)
        finished = status.finish_sync(self._clock())
        if self._on_progress is not None:
            self._on_progress(account_id, None)
        if counter is None:
            return finished
        return replace(finished, last_transfers=counter.take())

    def _cancel_quiet_timer(self, account_id: AccountId) -> None:
        cancel = self._quiet_timers.pop(account_id, None)
        if cancel is not None:
            cancel()

    def _follow_reachability(
        self, account_id: AccountId, status: SyncStatus, text: str
    ) -> SyncStatus:
        """Mark the account offline while the client cannot reach OneDrive,
        and rate limited while Microsoft slows it down.

        In ``--monitor`` the client keeps running and tries again itself,
        so the account stays active; the mark goes once it says the
        connection is back, or at the end of its next cycle.
        """
        if is_network_failure(text):
            self._unreachable.add(account_id)
            if status.state in _REPORTED_ONLINE_OR_NOT and not status.offline:
                status = replace(status, offline=True)
                self._book.set(status)
        elif is_network_restored(text) and status.offline:
            status = replace(status, offline=False)
            self._book.set(status)
        elif (
            is_throttled(text)
            and status.state in _REPORTED_ONLINE_OR_NOT
            and not status.rate_limited
        ):
            # The client waits as long as Microsoft asks, then goes on; the
            # mark goes at the end of the cycle.
            status = replace(status, rate_limited=True)
            self._book.set(status)
        return status

    def _on_finished(self, account_id: AccountId, result: ProcessResult) -> None:
        self._processes.pop(account_id, None)
        unreachable = account_id in self._unreachable
        self._unreachable.discard(account_id)
        if self._on_progress is not None:
            self._on_progress(account_id, None)
        self._cancel_quiet_timer(account_id)
        self._in_cycle.discard(account_id)
        reconciled_folder = self._reconciling.pop(account_id, None)
        damaged = account_id in self._database_damaged
        self._database_damaged.discard(account_id)
        damage: _Damage | None = None
        if damaged:
            # The client asks for --resync, but even that cannot remove a
            # damaged database: it is set aside instead, before the lock goes.
            self._resync_requested.discard(account_id)
            damage = self._set_aside_after_run(account_id, reconciled_folder)
        lock = self._locks.pop(account_id, None)
        if lock is not None:
            lock.release()
        status = self._book.get(account_id)
        if reconciled_folder is not None and result.succeeded:
            # Only a complete run counts; a stopped one is confirmed again.
            try:
                self._config_store.mark_two_way_ready(account_id, reconciled_folder)
            except OSError as error:
                _log.error("Could not record the first two-way run: %s", error)
        self._record_applied_rules(account_id, result)

        stopped_at_limit = account_id in self._stopped_at_limit
        self._stopped_at_limit.discard(account_id)
        # A monitor only ends when asked to: anything else is unexpected.
        ended_unexpectedly = (
            account_id in self._supervised
            and result.exit_status is not ExitStatus.STOPPED
        )
        if result.exit_status is ExitStatus.STOPPED or (
            # The refusal counts even if the client exited with 0.
            result.succeeded and not stopped_at_limit and not ended_unexpectedly
        ):
            # The process is gone either way; keep only the last sync time
            # and what the last cycle did (or the unfinished one, if stopped).
            counter = self._transfers.pop(account_id, None)
            self._book.set(
                SyncStatus(
                    account_id=account_id,
                    last_sync_at=status.last_sync_at,
                    warning_message=status.warning_message,
                    last_transfers=(
                        counter.take()
                        if counter is not None and counter.counted
                        else status.last_transfers
                    ),
                )
            )
            return

        details = result.error_output[-1] if result.error_output else None
        reason = {
            ExitStatus.FAILED_TO_START: "The OneDrive client could not be started.",
            ExitStatus.CRASHED: "The OneDrive client stopped unexpectedly.",
            ExitStatus.NORMAL: (
                "The OneDrive client ended by itself."
                if result.exit_code == 0
                else f"The OneDrive client exited with code {result.exit_code}."
            ),
        }.get(
            result.exit_status,
            f"The OneDrive client exited with code {result.exit_code}.",
        )
        message = f"{reason} {details}" if details else reason
        sign_in_required = account_id in self._sign_in_lost
        offline = unreachable and not sign_in_required
        if sign_in_required:
            message = SIGN_IN_EXPIRED
        elif offline:
            message = OFFLINE
        elif damage is not None:
            message = damage.message
        elif account_id in self._resync_requested:
            message = RESYNC_REQUIRED
        elif stopped_at_limit:
            message = DELETION_LIMIT_REACHED
        deletion_limit_exceeded = stopped_at_limit and not sign_in_required
        # Merging both sides again must be confirmed first.
        reconciliation_required = (
            damage is not None
            and damage.reconciliation_required
            and not sign_in_required
            and not offline
        )
        if status.is_active:
            self._book.set(
                status.fail(
                    message,
                    sign_in_required=sign_in_required,
                    reconciliation_required=reconciliation_required,
                    deletion_limit_exceeded=deletion_limit_exceeded,
                    offline=offline,
                )
            )
        else:
            self._book.set(
                replace(
                    status,
                    state=SyncState.ERROR,
                    error_message=message,
                    sign_in_required=sign_in_required,
                    reconciliation_required=reconciliation_required,
                    deletion_limit_exceeded=deletion_limit_exceeded,
                    offline=offline,
                )
            )
        if account_id in self._resync_requested or (
            damage is not None and not damage.set_aside
        ):
            # Only a confirmed full comparison can follow, not a new start;
            # or the damaged database is still in the way.
            self._stop_supervising(account_id)
        else:
            self._plan_restart(account_id)

    def _set_aside_after_run(
        self, account_id: AccountId, reconciled_folder: Path | None
    ) -> _Damage:
        """Set aside the database the client said is damaged (D36).

        A two-way account then has to confirm a merge again, unless it was
        never merged: this run was that merge (``reconciled_folder``), or
        the account is one-way, and the next run simply rebuilds it.
        """
        database = self._config_store.config_dir(account_id) / DATABASE_FILE_NAME
        try:
            set_aside(database)
        except OSError as error:
            _log.error("Could not set the OneDrive database aside: %s", error)
            return _Damage(
                RECORD_NOT_SET_ASIDE.format(error=error),
                set_aside=False,
                reconciliation_required=False,
            )
        try:
            merged_before = self._config_store.forget_two_way(account_id)
        except OSError as error:
            _log.error("Could not forget the first two-way run: %s", error)
            merged_before = True  # its marker stays; asking again is safer
        if merged_before or reconciled_folder is not None:
            return _Damage(
                RECORD_DAMAGED_TWO_WAY.format(name=DATABASE_FILE_NAME),
                set_aside=True,
                reconciliation_required=True,
            )
        return _Damage(
            RECORD_DAMAGED.format(name=DATABASE_FILE_NAME)
            + " It is rebuilt by the next run.",
            set_aside=True,
            reconciliation_required=False,
        )

    def _record_applied_rules(
        self, account_id: AccountId, result: ProcessResult
    ) -> None:
        """Remember the rules the client accepted, so a later change of the
        chosen folders is noticed (D28).

        The client checks its rules when it starts and exits asking for a
        resync if they changed; a run that went on accepted them. A full
        comparison must complete, though: one stopped half-way is asked for
        again.
        """
        signature = self._applying.pop(account_id, None)
        resyncing = account_id in self._resyncing
        self._resyncing.discard(account_id)
        if signature is None or account_id in self._resync_requested:
            return
        stopped = result.exit_status is ExitStatus.STOPPED
        if not (result.succeeded or (stopped and not resyncing)):
            return
        if self._config_store.applied_selection(account_id) == signature:
            return
        try:
            self._config_store.mark_selection_applied(account_id, signature)
        except OSError as error:
            _log.error("Could not record the chosen folders: %s", error)

    def _detection_result(self) -> ClientDetection:
        if self._detection is None:
            self._detection = self._detect()
        return self._detection


def _relative(text: str) -> PurePosixPath | None:
    """A path the client printed (``./a/b`` or ``a/b``), inside its folder."""
    path = PurePosixPath(text)
    if path.is_absolute() or ".." in path.parts or not path.parts:
        return None
    return path
