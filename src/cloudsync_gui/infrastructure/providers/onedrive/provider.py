"""The OneDrive implementation of the CloudProvider contract (Adapter Pattern)."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.locations import (
    private_data_roots,
    touches_private_data,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputLine,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)
from cloudsync_gui.infrastructure.providers.onedrive.commands import (
    OneDriveCommandBuilder,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    OneDriveConfig,
    OneDriveConfigStore,
)
from cloudsync_gui.infrastructure.providers.onedrive.detection import (
    ClientDetection,
    detect_onedrive_client,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    OneDriveEvent,
    classify_line,
    is_authentication_failure,
    is_resync_request,
)
from cloudsync_gui.infrastructure.timers import Cancel, Scheduler, qt_schedule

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

type CommandChoice = Callable[[OneDriveCommandBuilder, Path], ProcessSpec]
"""Which client command a run uses: continuous monitor or a single sync."""

SIGN_IN_EXPIRED = (
    "The sign-in of this account has expired or was revoked. Sign in again."
)

TOKEN_FILE_NAME = "refresh_token"
"""Written by the client into the config directory after a successful login."""

type Detector = Callable[[], ClientDetection]
type Clock = Callable[[], datetime]
type StatusListener = Callable[[SyncStatus], None]


def utc_now() -> datetime:
    """The current time, timezone-aware as the domain requires."""
    return datetime.now(UTC)


class OneDriveProvider(CloudProvider):
    """Runs one ``onedrive --monitor`` process per account.

    Translates the generic CloudProvider calls into configuration files and
    client commands, and keeps a SyncStatus for every account it handles.
    """

    def __init__(
        self,
        runner: ProcessRunner,
        config_store: OneDriveConfigStore,
        *,
        detect: Detector = detect_onedrive_client,
        clock: Clock = utc_now,
        on_status_changed: StatusListener | None = None,
        protected_folders: Sequence[Path] | None = None,
        schedule: Scheduler = qt_schedule,
        stop_grace_period: float = STOP_GRACE_PERIOD,
    ) -> None:
        self._runner = runner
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
        self._on_status_changed = on_status_changed
        self._detection: ClientDetection | None = None
        self._statuses: dict[AccountId, SyncStatus] = {}
        self._processes: dict[AccountId, ProcessHandle] = {}
        self._sign_in_lost: set[AccountId] = set()
        self._resync_requested: set[AccountId] = set()
        self._in_cycle: set[AccountId] = set()
        """Accounts in a monitor cycle the client reports the end of."""
        self._quiet_timers: dict[AccountId, Cancel] = {}
        """For activity between cycles, which has no end message."""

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
        return self._statuses.get(account.id, SyncStatus(account_id=account.id))

    def start_sync(self, account: CloudAccount) -> None:
        """Write the account's configuration and start ``onedrive --monitor``.

        Problems found before the client is started (no client, not signed
        in, a configuration change that needs a resync) put the account into
        the error state with an explanation instead of starting anything.
        """
        self._run(account, lambda builder, confdir: builder.monitor(confdir))

    def sync_now(self, account: CloudAccount) -> None:
        """Run ``onedrive --sync`` once: one full synchronization, then exit.

        The same checks as for :meth:`start_sync` come first. When the run
        ends without error the account is stopped again, with the time of
        this synchronization as its last one.
        """
        self._run(account, lambda builder, confdir: builder.sync_once(confdir))

    def _run(self, account: CloudAccount, command: CommandChoice) -> None:
        status = self.get_status(account)
        if status.is_active:
            return
        self._set(status.transition_to(SyncState.STARTING))

        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            self._fail(account.id, "The OneDrive client is missing or unsupported.")
            return

        # Checked again here, not only in the wizard: the accounts file can
        # be edited by hand.
        if touches_private_data(
            account.sync_target.local_path, self._protected_folders
        ):
            self._fail(
                account.id,
                "The local folder holds or is inside private settings and "
                "sign-in data, which must never be uploaded.",
            )
            return

        try:
            written = self._config_store.write(
                account.id, OneDriveConfig.for_account(account)
            )
        except (OSError, ValueError) as error:
            self._fail(account.id, f"Could not write the configuration: {error}")
            return

        if written.resync_required:
            self._fail(account.id, RESYNC_REQUIRED)
            return
        if not (written.config_dir / TOKEN_FILE_NAME).exists():
            # Starting the client now would make it wait for an interactive
            # login on a terminal the user cannot see.
            self._fail(
                account.id, "This account is not signed in yet.", sign_in_required=True
            )
            return

        spec = command(OneDriveCommandBuilder(detection.executable), written.config_dir)
        self._sign_in_lost.discard(account.id)
        self._resync_requested.discard(account.id)
        self._processes[account.id] = self._runner.start(
            spec,
            on_output=lambda line: self._on_output(account.id, line),
            on_finished=lambda result: self._on_finished(account.id, result),
        )

    def stop_sync(self, account: CloudAccount) -> None:
        handle = self._processes.get(account.id)
        status = self.get_status(account)
        if handle is None or not status.can_transition_to(SyncState.STOPPING):
            return
        self._set(status.transition_to(SyncState.STOPPING))
        _log.info("Stopping OneDrive for %s", account.id)
        handle.stop(grace_period=self._stop_grace_period)

    def _on_output(self, account_id: AccountId, line: OutputLine) -> None:
        """Follow the client's progress messages to keep the status current."""
        if is_authentication_failure(line.text):
            # Remembered: the client may print more lines before it exits.
            self._sign_in_lost.add(account_id)
        if is_resync_request(line.text):
            self._resync_requested.add(account_id)
        event = classify_line(line.text)
        status = self._statuses.get(account_id)
        if event is None or status is None:
            return

        if event is OneDriveEvent.SYNC_STARTED:
            self._in_cycle.add(account_id)
            self._cancel_quiet_timer(account_id)
            if status.can_transition_to(SyncState.SYNCING):
                self._set(status.transition_to(SyncState.SYNCING))
        elif event is OneDriveEvent.SYNC_COMPLETED:
            self._in_cycle.discard(account_id)
            self._cancel_quiet_timer(account_id)
            if status.state is SyncState.SYNCING:
                self._set(status.finish_sync(self._clock()))
            elif status.state is SyncState.STARTING:
                # The start message can be missed; the completion still counts.
                syncing = status.transition_to(SyncState.SYNCING)
                self._set(syncing.finish_sync(self._clock()))
        elif event is OneDriveEvent.ACTIVITY:
            if status.state in (SyncState.IDLE, SyncState.STARTING):
                self._set(status.transition_to(SyncState.SYNCING))
            if account_id not in self._in_cycle:
                self._restart_quiet_timer(account_id)

    def _restart_quiet_timer(self, account_id: AccountId) -> None:
        """Count the account as up to date once it has been quiet a while."""
        self._cancel_quiet_timer(account_id)

        def quiet() -> None:
            self._quiet_timers.pop(account_id, None)
            status = self._statuses.get(account_id)
            if (
                status is not None
                and status.state is SyncState.SYNCING
                and account_id not in self._in_cycle
            ):
                self._set(status.finish_sync(self._clock()))

        self._quiet_timers[account_id] = self._schedule(QUIET_PERIOD, quiet)

    def _cancel_quiet_timer(self, account_id: AccountId) -> None:
        cancel = self._quiet_timers.pop(account_id, None)
        if cancel is not None:
            cancel()

    def _on_finished(self, account_id: AccountId, result: ProcessResult) -> None:
        self._processes.pop(account_id, None)
        self._cancel_quiet_timer(account_id)
        self._in_cycle.discard(account_id)
        status = self._statuses.get(account_id, SyncStatus(account_id=account_id))

        if result.exit_status is ExitStatus.STOPPED or result.succeeded:
            # The process is gone either way; keep only the last sync time.
            self._set(
                SyncStatus(account_id=account_id, last_sync_at=status.last_sync_at)
            )
            return

        details = result.error_output[-1] if result.error_output else None
        reason = {
            ExitStatus.FAILED_TO_START: "The OneDrive client could not be started.",
            ExitStatus.CRASHED: "The OneDrive client stopped unexpectedly.",
        }.get(
            result.exit_status,
            f"The OneDrive client exited with code {result.exit_code}.",
        )
        message = f"{reason} {details}" if details else reason
        sign_in_required = account_id in self._sign_in_lost
        if sign_in_required:
            message = SIGN_IN_EXPIRED
        elif account_id in self._resync_requested:
            message = RESYNC_REQUIRED
        if status.is_active:
            self._set(status.fail(message, sign_in_required=sign_in_required))
        else:
            self._set(
                replace(
                    status,
                    state=SyncState.ERROR,
                    error_message=message,
                    sign_in_required=sign_in_required,
                )
            )

    def _fail(
        self, account_id: AccountId, message: str, *, sign_in_required: bool = False
    ) -> None:
        self._set(
            self._statuses[account_id].fail(message, sign_in_required=sign_in_required)
        )

    def _set(self, status: SyncStatus) -> None:
        previous = self._statuses.get(status.account_id)
        self._statuses[status.account_id] = status
        if status != previous and self._on_status_changed is not None:
            self._on_status_changed(status)

    def _detection_result(self) -> ClientDetection:
        if self._detection is None:
            self._detection = self._detect()
        return self._detection
