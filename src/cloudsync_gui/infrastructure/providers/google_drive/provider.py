"""The Google Drive implementation of the CloudProvider contract."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    OAuthClient,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.locations import (
    private_data_roots,
    touches_private_data,
)
from cloudsync_gui.infrastructure.locks import Lock, try_lock
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputLine,
    OutputStream,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
)
from cloudsync_gui.infrastructure.processes.inspection import (
    ProcessLister,
    list_processes,
)
from cloudsync_gui.infrastructure.providers.google_drive.backups import (
    default_backup_root,
    new_backup_dir,
    restore_interrupted,
)
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    GoogleDriveCommandBuilder,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    DriveScope,
    DriveSettings,
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RcloneDetection,
    detect_rclone,
)
from cloudsync_gui.infrastructure.providers.google_drive.instances import (
    transfers_using,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    is_authentication_failure,
)
from cloudsync_gui.infrastructure.providers.google_drive.storage import (
    StorageResult,
    parse_about_json,
)
from cloudsync_gui.infrastructure.providers.statuses import StatusBook, StatusListener

type Detector = Callable[[], RcloneDetection]
type StorageCallback = Callable[[StorageResult], None]
type Clock = Callable[[], datetime]

_log = logging.getLogger(__name__)

SIGN_IN_EXPIRED = (
    "The Google sign-in of this account has expired or was revoked. Sign in again."
)

SYNC_NOT_AVAILABLE = (
    "Google Drive synchronization in this direction is not available in this "
    "version yet. Download-only accounts can already be synchronized."
)

LOCK_FILE_NAME = ".cloudsync.lock"
"""Held in the account's configuration directory while rclone transfers."""

STOP_GRACE_PERIOD = 10.0
"""Seconds rclone gets to exit by itself. On SIGTERM v1.76.0 exits at once
and deletes its unfinished ``.partial`` file, so this is plenty."""

_EXIT_REASONS = {
    1: "rclone did not accept the download command.",
    3: "The Google Drive folder {remote} does not exist.",
    5: "The download failed with a temporary error, such as a lost connection. "
    "Try again later.",
    6: "Some files could not be downloaded.",
    7: "The download failed with an error that retrying cannot fix.",
}
"""rclone's documented exit codes that have a clearer explanation."""


def utc_now() -> datetime:
    """The current time, timezone-aware as the domain requires."""
    return datetime.now(UTC)


def settings_for(
    account: CloudAccount, client: OAuthClient | None = None
) -> DriveSettings:
    """The rclone remote settings for ``account``.

    A download-only account only ever needs to read, so it asks Google for
    read-only access: even a bug could then not change anything online.
    Without ``client``, the client already stored for the account is kept.
    """
    scope = (
        DriveScope.READ_ONLY
        if account.sync_target.direction is SyncDirection.DOWNLOAD_ONLY
        else DriveScope.FULL
    )
    return DriveSettings.with_client(scope, client)


@dataclass(slots=True)
class _Run:
    """A transfer in progress for one account."""

    handle: ProcessHandle
    lock: Lock
    account: CloudAccount
    backup_dir: Path
    sign_in_lost: bool = False


class GoogleDriveProvider(CloudProvider):
    """Runs rclone for Google Drive accounts.

    rclone has no continuous monitor mode like the OneDrive client: every
    operation is a single run. Download-only accounts are synchronized with
    ``rclone copy``, which never deletes anything; two-way and upload-only
    synchronization come in the next steps. Until the scheduler (stage 11)
    repeats runs, :meth:`start_sync` performs one run, like :meth:`sync_now`.
    """

    def __init__(
        self,
        runner: ProcessRunner,
        config_store: RcloneConfigStore,
        *,
        detect: Detector = detect_rclone,
        on_status_changed: StatusListener | None = None,
        clock: Clock = utc_now,
        backup_root: Path | None = None,
        protected_folders: Sequence[Path] | None = None,
        find_processes: ProcessLister = list_processes,
        stop_grace_period: float = STOP_GRACE_PERIOD,
    ) -> None:
        self._runner = runner
        self._config_store = config_store
        self._detect = detect
        self._detection: RcloneDetection | None = None
        self._book = StatusBook(on_status_changed)
        self._clock = clock
        self._backup_root = backup_root or default_backup_root()
        self._protected_folders = (
            tuple(protected_folders)
            if protected_folders is not None
            else private_data_roots()
        )
        self._find_processes = find_processes
        self._stop_grace_period = stop_grace_period
        self._runs: dict[AccountId, _Run] = {}

    @property
    def provider_type(self) -> ProviderType:
        return ProviderType.GOOGLE_DRIVE

    def check_engine(self) -> EngineInfo:
        return self._detection_result().info

    def refresh_engine(self) -> EngineInfo:
        """Detect rclone again, e.g. after the user has installed it."""
        self._detection = None
        return self.check_engine()

    def get_status(self, account: CloudAccount) -> SyncStatus:
        return self._book.get(account.id)

    def start_sync(self, account: CloudAccount) -> None:
        """Synchronize the account once; the scheduler will repeat it later."""
        self._run(account)

    def sync_now(self, account: CloudAccount) -> None:
        """Synchronize the account once, then stop.

        A download-only account runs ``rclone copy`` from Drive into the
        local folder. Every precondition is checked first, in an order that
        gives the most useful explanation if one fails.
        """
        self._run(account)

    def stop_sync(self, account: CloudAccount) -> None:
        """Ask a running transfer to stop; it is killed after a grace period."""
        run = self._runs.get(account.id)
        status = self.get_status(account)
        if run is None or not status.can_transition_to(SyncState.STOPPING):
            return
        self._book.set(status.transition_to(SyncState.STOPPING))
        _log.info("Stopping rclone for %s", account.id)
        run.handle.stop(grace_period=self._stop_grace_period)

    def _run(self, account: CloudAccount) -> None:
        status = self.get_status(account)
        if status.is_active:
            return
        self._book.set(status.transition_to(SyncState.STARTING))

        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            reason = detection.info.unsupported_reason
            self._book.fail(account.id, reason or "rclone is missing or unsupported.")
            return

        # Checked again here, not only in the wizard: the accounts file can
        # be edited by hand, and a download into ~/.config would overwrite
        # the settings of other programs.
        local_folder = account.sync_target.local_path
        if touches_private_data(local_folder, self._protected_folders):
            self._book.fail(
                account.id,
                "The local folder holds or is inside private settings and "
                "sign-in data, which must never be synchronized.",
            )
            return

        try:
            self._config_store.write(account.id, settings_for(account))
            signed_in = self._config_store.has_token(account.id)
        except (OSError, ValueError) as error:
            self._book.fail(account.id, f"Could not write the configuration: {error}")
            return

        if not signed_in:
            self._book.fail(
                account.id, "This account is not signed in yet.", sign_in_required=True
            )
            return

        if account.sync_target.direction is not SyncDirection.DOWNLOAD_ONLY:
            self._book.fail(account.id, SYNC_NOT_AVAILABLE)
            return

        try:
            files = self._config_store.files(account.id)
        except OSError as error:
            # E.g. the keyring holding the configuration password is locked.
            self._book.fail(account.id, str(error))
            return

        conflict = self._conflict(files.config_file)
        if conflict is not None:
            self._book.fail(account.id, conflict)
            return

        try:
            backup_dir = new_backup_dir(self._backup_root, account.id, self._clock())
            spec = GoogleDriveCommandBuilder(detection.executable).download(
                files, account.sync_target.remote_path, local_folder, backup_dir
            )
        except (OSError, ValueError) as error:
            self._book.fail(account.id, f"Could not prepare the download: {error}")
            return

        try:
            lock = try_lock(files.config_file.parent / LOCK_FILE_NAME)
        except OSError as error:
            self._book.fail(account.id, f"Could not lock the account: {error}")
            return
        if lock is None:
            self._book.fail(
                account.id,
                "This account is being synchronized by another CloudSync GUI window.",
            )
            return

        _log.info("Downloading Google Drive files for %s", account.id)
        self._book.set(self.get_status(account).transition_to(SyncState.SYNCING))
        handle = self._runner.start(
            spec,
            on_output=lambda line: self._on_output(account.id, line),
            on_finished=lambda result: self._on_finished(account.id, result),
        )
        self._runs[account.id] = _Run(handle, lock, account, backup_dir)

    def _conflict(self, config_file: Path) -> str | None:
        """Why another rclone process makes starting a transfer unsafe."""
        try:
            others = transfers_using(config_file, self._find_processes())
        except OSError as error:
            _log.warning("Could not list running rclone processes: %s", error)
            return None
        if not others:
            return None
        return (
            f"Another rclone process ({others[0].pid}) is already transferring "
            "this account's files, perhaps one left running by an earlier "
            "session. Stop it before synchronizing."
        )

    def _on_output(self, account_id: AccountId, line: OutputLine) -> None:
        run = self._runs.get(account_id)
        if (
            run is not None
            and line.stream is OutputStream.STDERR
            and is_authentication_failure(line.text)
        ):
            # Remembered: only the last lines are kept in the result.
            run.sign_in_lost = True

    def _on_finished(self, account_id: AccountId, result: ProcessResult) -> None:
        run = self._runs.pop(account_id, None)
        if run is not None:
            run.lock.release()
        status = self._book.get(account_id)

        if result.succeeded:
            self._book.set(
                SyncStatus(account_id=account_id, last_sync_at=self._clock())
            )
            return

        restore_error = self._restore(run)
        if result.exit_status is ExitStatus.STOPPED and restore_error is None:
            self._book.set(
                SyncStatus(account_id=account_id, last_sync_at=status.last_sync_at)
            )
            return

        sign_in_required = (run is not None and run.sign_in_lost) or any(
            map(is_authentication_failure, result.error_output)
        )
        if sign_in_required:
            message = SIGN_IN_EXPIRED
        elif result.exit_status is ExitStatus.STOPPED:
            message = "The download was stopped."
        else:
            message = self._failure_message(run, result)
        if restore_error is not None:
            message = f"{message} {restore_error}"
        if status.is_active:
            self._book.set(status.fail(message, sign_in_required=sign_in_required))
        else:
            self._book.set(
                replace(
                    status,
                    state=SyncState.ERROR,
                    error_message=message,
                    sign_in_required=sign_in_required,
                )
            )

    @staticmethod
    def _restore(run: _Run | None) -> str | None:
        """Bring back files an unfinished run moved away; why not, if it failed."""
        if run is None:
            return None
        try:
            restore_interrupted(run.backup_dir, run.account.sync_target.local_path)
        except OSError as error:
            _log.error("Could not restore files from %s: %s", run.backup_dir, error)
            return (
                "Some replaced local files could not be put back; they are "
                f"kept in {run.backup_dir}."
            )
        return None

    @staticmethod
    def _failure_message(run: _Run | None, result: ProcessResult) -> str:
        if result.exit_status is ExitStatus.FAILED_TO_START:
            reason = "rclone could not be started."
        elif result.exit_status is ExitStatus.CRASHED:
            reason = "rclone stopped unexpectedly."
        else:
            remote = run.account.sync_target.remote_path if run is not None else ""
            reason = _EXIT_REASONS.get(
                result.exit_code or 0,
                f"The download failed (rclone exit code {result.exit_code}).",
            ).format(remote=remote)
        details = result.error_output[-1] if result.error_output else None
        return f"{reason} {details}" if details else reason

    def fetch_storage(self, account: CloudAccount, on_result: StorageCallback) -> None:
        """Ask Google how much space the account has; answer through ``on_result``.

        Runs ``rclone about`` without blocking. ``on_result`` is called exactly
        once, with the usage or with an explanation of what went wrong.
        """
        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            on_result(StorageResult(None, "rclone is missing or unsupported."))
            return
        try:
            if not self._config_store.has_token(account.id):
                on_result(
                    StorageResult(
                        None,
                        "This account is not signed in yet.",
                        sign_in_required=True,
                    )
                )
                return
            files = self._config_store.files(account.id)
        except OSError as error:
            # E.g. the keyring holding the configuration password is locked.
            on_result(StorageResult(None, str(error)))
            return

        stdout: list[str] = []

        def collect(line: OutputLine) -> None:
            if line.stream is OutputStream.STDOUT:
                stdout.append(line.text)

        def finished(result: ProcessResult) -> None:
            if not result.succeeded:
                if any(map(is_authentication_failure, result.error_output)):
                    on_result(
                        StorageResult(None, SIGN_IN_EXPIRED, sign_in_required=True)
                    )
                    return
                details = result.error_output[-1] if result.error_output else ""
                message = f"Could not read the storage usage. {details}".strip()
                on_result(StorageResult(None, message))
                return
            try:
                on_result(StorageResult(parse_about_json("\n".join(stdout))))
            except ValueError as error:
                on_result(StorageResult(None, str(error)))

        spec = GoogleDriveCommandBuilder(detection.executable).about(files)
        self._runner.start(spec, on_output=collect, on_finished=finished)

    def _detection_result(self) -> RcloneDetection:
        if self._detection is None:
            self._detection = self._detect()
        return self._detection
