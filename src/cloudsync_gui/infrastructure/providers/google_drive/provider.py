"""The Google Drive implementation of the CloudProvider contract."""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.contracts import (
    BrowsingProvider,
    CancelCheck,
    CancelListing,
    CancelPreview,
    CompatibilityCallback,
    CompatibilityCheckingProvider,
    CredentialStoreError,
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
    EngineInfo,
    FolderListing,
    FolderListingFailure,
    OAuthClient,
    PreviewFailure,
    ProviderType,
    StorageResult,
    SyncConflict,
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
    ProcessSpec,
)
from cloudsync_gui.infrastructure.processes.inspection import (
    ProcessLister,
    RunningProcess,
    list_processes,
)
from cloudsync_gui.infrastructure.processes.orphans import Terminator, ask_to_stop
from cloudsync_gui.infrastructure.providers.google_drive.backups import (
    default_backup_root,
    new_backup_dir,
    restore_interrupted,
)
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    ACCESS_CHECK_FILE,
    CONFLICT_SUFFIX,
    DEFAULT_MAX_LOCK_MINUTES,
    RESOLUTION_FOR_POLICY,
    BisyncPolicy,
    access_check_ready,
    ensure_access_check_file,
    forget_reconciliation,
    is_reconciled,
    mark_access_check_ready,
    mark_reconciled,
    reconciled_with_other_export_format,
    reconciled_with_other_folders,
    remove_stale_locks,
    sign_in_fingerprint,
)
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    GoogleDriveCommandBuilder,
    remote_spec,
)
from cloudsync_gui.infrastructure.providers.google_drive.compatibility import (
    drive_compatibility,
    parse_export_formats,
    parse_listing,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    DriveScope,
    DriveSettings,
    RcloneAccountFiles,
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RcloneDetection,
    detect_rclone,
)
from cloudsync_gui.infrastructure.providers.google_drive.filters import (
    filter_rules,
    filters_signature,
    rclone_filters,
)
from cloudsync_gui.infrastructure.providers.google_drive.instances import (
    transfers_using,
)
from cloudsync_gui.infrastructure.providers.google_drive.interruptions import (
    ended_by_itself,
    interrupted_run,
    mark_run_ended,
    mark_run_started,
    set_aside_partials,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    AccessFailure,
    BisyncConflictReader,
    DryRunReader,
    MassDeletion,
    ProgressReader,
    TransferReader,
    access_failure,
    duplicate_notice,
    failure_detail,
    is_authentication_failure,
    is_network_failure,
    is_rate_limited,
    lock_found,
    mass_deletion,
    needs_resync,
    unexportable_document_type,
)
from cloudsync_gui.infrastructure.providers.google_drive.storage import (
    parse_about_json,
    parse_folder_list_json,
)
from cloudsync_gui.infrastructure.providers.statuses import (
    ConflictListener,
    DryRunProblems,
    ProgressListener,
    StatusBook,
    StatusListener,
)

type Detector = Callable[[], RcloneDetection]
type Clock = Callable[[], datetime]

_log = logging.getLogger(__name__)

SIGN_IN_EXPIRED = (
    "The Google sign-in of this account has expired or was revoked. Sign in again."
)

OFFLINE = "Google Drive could not be reached. Check the internet connection."

RATE_LIMITED = (
    "Google Drive is refusing requests from this account for a while (rate "
    "limit). Synchronization is tried again later."
)

SHARED_CLIENT_HINT = (
    " rclone's shared Google client is limited often; your own Google OAuth "
    "client avoids that (add the account again to use one)."
)

SLOWED_DOWN = (
    "Google Drive refused some requests for a while (rate limit); the run "
    "finished, but more slowly."
)

MASS_DELETION = (
    "The two-way synchronization stopped without changing anything: {count} "
    "of {total} files disappeared {found}, more than {percent}%, and would "
    "have been deleted {other} as well. This protects against a folder that "
    "was emptied or not mounted by mistake. Check both folders before "
    "synchronizing again."
)

RECONCILIATION_REQUIRED = (
    "Two-way synchronization of this account needs a full comparison of the "
    "local and the Google Drive folder, which copies what is missing on each "
    "side: the first time, and again after signing in anew or choosing other "
    "folders. It runs only after you confirm it."
)

STATE_LOST = (
    "The saved state of this account's two-way synchronization is missing or "
    "damaged, so changes can no longer be told apart from deletions. A new "
    "full comparison of both folders is needed; it runs only after you "
    "confirm it."
)

LOCKED_BY_EARLIER_RUN = (
    "An earlier two-way synchronization of this account did not finish and "
    "left its lock behind. It is released automatically within "
    f"{DEFAULT_MAX_LOCK_MINUTES} minutes; try again then."
)

HERE = "on this computer"
ONLINE = "in Google Drive"

SELECTION_CHANGED = (
    "The folders chosen for this account changed. Two-way synchronization needs "
    "a new full comparison of the local and the Google Drive folder first; it "
    "runs only after you confirm it. Folders no longer chosen stay where they "
    "are, on both sides, and are no longer synchronized."
)

NOT_TWO_WAY = "Only two-way accounts have a first, full synchronization."

NOTHING_TO_FORCE = (
    "Only two-way synchronizations delete files, so only they can stop at the "
    "deletion limit."
)

LEFT_RUNNING = (
    "An rclone process ({pid}) was still transferring this account's files, left "
    "running when CloudSync GUI ended unexpectedly. It was asked to stop, so "
    "synchronization can run again shortly."
)

LOCK_FILE_NAME = ".cloudsync.lock"
"""Held in the account's configuration directory while rclone transfers."""

STOP_GRACE_PERIOD = 10.0
"""Seconds ``rclone copy`` gets to exit by itself. On SIGTERM v1.76.0 exits
at once and deletes its unfinished ``.partial`` file, so this is plenty."""

CHECK_FILE_MISSING_HERE = (
    "The check file {file} is missing from the folder {local} on this "
    "computer, so nothing was synchronized: is it the right folder? If you "
    "deleted the file, copy it back from the Google Drive folder {remote}."
)
FOLDER_EMPTY_HERE = (
    "The folder {local} on this computer is empty, so nothing was "
    "synchronized: synchronizing would delete every file in Google Drive. Is "
    "it the right folder, and is its drive mounted?"
)
FOLDER_EMPTY_ONLINE = (
    "The Google Drive folder {remote} is empty, so nothing was synchronized: "
    "synchronizing would delete every file here. Was the folder moved, "
    "renamed or emptied online?"
)
CHECK_FILE_MISSING_ONLINE = (
    "The check file {file} is missing from the Google Drive folder {remote}, "
    "so nothing was synchronized: was the folder moved, renamed or emptied "
    "online? If you deleted the file, copy it back from {local}."
)

TWO_WAY_STOP_GRACE_PERIOD = 60.0
"""Seconds ``rclone bisync`` gets to exit by itself.

On SIGTERM bisync shuts down gracefully: it cancels the transfers in
progress, removes their partial files, saves usable listings and deletes its
lock, so the next run continues normally. With v1.76.0 that took about 30 s.
Killing it earlier leaves a lock, unsaved listings and partial files."""

_EXIT_REASONS = {
    1: "rclone did not accept the {operation} command.",
    3: "{missing}",
    5: "The {operation} failed with a temporary error, such as a lost "
    "connection. Try again later.",
    6: "Some files could not be {done}.",
    7: "The {operation} failed with an error that retrying cannot fix.",
}
"""rclone's documented exit codes that have a clearer explanation."""


@dataclass(frozen=True, slots=True)
class _Operation:
    """The words a one-way transfer is described with."""

    name: str
    done: str
    missing_source: str
    """Exit code 3: the folder copied from was not found."""


DOWNLOAD = _Operation(
    "download", "downloaded", "The Google Drive folder {remote} does not exist."
)
UPLOAD = _Operation(
    "upload",
    "uploaded",
    "The local folder {local} does not exist or is not available.",
)
TWO_WAY = _Operation(
    "two-way synchronization",
    "synchronized",
    "The local folder {local} or the Google Drive folder {remote} does not exist.",
)
RECONCILE = _Operation(
    "first two-way synchronization",
    "synchronized",
    "The local folder {local} or the Google Drive folder {remote} does not exist.",
)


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


@dataclass(frozen=True, slots=True)
class _Refusal:
    """Why a run (or its preview) cannot start."""

    message: str
    sign_in_required: bool = False
    reconciliation_required: bool = False


@dataclass(frozen=True, slots=True)
class _Plan:
    """A run that may start: its command and what it needs afterwards."""

    spec: ProcessSpec
    files: RcloneAccountFiles
    operation: _Operation
    backup_dir: Path | None
    workdir: Path | None
    sign_in: str | None
    carries_check_file: bool = False
    """A two-way run that still has to copy the check file to the other
    side: the first run, or the first one since the check was introduced."""
    filters: str | None = None
    """The signature of the run's filter rules (D29); None: no filters."""
    account_id: AccountId | None = None
    local_folder: Path | None = None


@dataclass(slots=True)
class _Run:
    """A transfer in progress for one account."""

    handle: ProcessHandle
    lock: Lock
    account: CloudAccount
    operation: _Operation
    backup_dir: Path | None
    """Where a download moves the local files it replaces; None for uploads,
    whose replaced versions stay in Google Drive's version history (D14)."""
    workdir: Path | None = None
    """bisync's state, for two-way runs."""
    sign_in: str | None = None
    """The sign-in the two-way run's listings belong to."""
    filters: str | None = None
    """The signature of the filter rules the listings are made with."""
    sign_in_lost: bool = False
    offline: bool = False
    rate_limited: bool = False
    mass_deletion: MassDeletion | None = None
    access: AccessFailure | None = None
    state_lost: bool = False
    locked: bool = False
    carries_check_file: bool = False
    unexportable_type: str | None = None
    duplicate_path: str | None = None
    set_aside: str | None = None
    """Unfinished downloads of an earlier, interrupted run moved away."""
    state_dir: Path | None = None
    """The account's configuration directory, where the run is noted."""
    transfers: TransferReader = field(default_factory=lambda: TransferReader(None))
    progress: ProgressReader = field(default_factory=ProgressReader)
    """What the run carried and deleted (stage 16)."""
    conflicts: BisyncConflictReader = field(
        default_factory=lambda: BisyncConflictReader(CONFLICT_SUFFIX)
    )


class GoogleDriveProvider(
    ReconcilingProvider,
    PreviewingProvider,
    ForcingProvider,
    BrowsingProvider,
    CompatibilityCheckingProvider,
    StorageReportingProvider,
):
    """Runs rclone for Google Drive accounts.

    rclone has no continuous monitor mode like the OneDrive client: every
    operation is a single run. One-way accounts are synchronized with
    ``rclone copy``, which never deletes anything on either side: from Drive
    for download-only accounts, to Drive for upload-only ones. Two-way
    accounts use ``rclone bisync``: once their initial reconciliation has
    been confirmed and has succeeded (:meth:`reconcile`), every run is an
    incremental bisync that carries changes and deletions both ways. Until
    the scheduler (stage 11) repeats runs, :meth:`start_sync` performs one
    run, like :meth:`sync_now`.
    """

    def __init__(
        self,
        runner: ProcessRunner,
        config_store: RcloneConfigStore,
        *,
        detect: Detector = detect_rclone,
        on_status_changed: StatusListener | None = None,
        on_conflicts: ConflictListener | None = None,
        on_progress: ProgressListener | None = None,
        clock: Clock = utc_now,
        backup_root: Path | None = None,
        protected_folders: Sequence[Path] | None = None,
        find_processes: ProcessLister = list_processes,
        stop_grace_period: float = STOP_GRACE_PERIOD,
        two_way_stop_grace_period: float = TWO_WAY_STOP_GRACE_PERIOD,
        terminate: Terminator = ask_to_stop,
    ) -> None:
        self._runner = runner
        self._terminate = terminate
        self._config_store = config_store
        self._detect = detect
        self._detection: RcloneDetection | None = None
        self._book = StatusBook(on_status_changed)
        self._on_conflicts = on_conflicts
        self._on_progress = on_progress
        self._clock = clock
        self._backup_root = backup_root or default_backup_root()
        self._protected_folders = (
            tuple(protected_folders)
            if protected_folders is not None
            else private_data_roots()
        )
        self._find_processes = find_processes
        self._stop_grace_period = stop_grace_period
        self._two_way_stop_grace_period = two_way_stop_grace_period
        self._runs: dict[AccountId, _Run] = {}
        self._set_aside: dict[AccountId, str] = {}
        """What was set aside before each account's next run (D36)."""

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

        A one-way account runs ``rclone copy`` in its direction. Every
        precondition is checked first, in an order that gives the most
        useful explanation if one fails.
        """
        self._run(account)

    def reconcile(self, account: CloudAccount) -> None:
        """Run the first two-way synchronization (``bisync --resync``, D15).

        Called only once the user has confirmed it. Nothing is deleted on
        either side; where a file differs, the newer version wins, and the
        replaced local one is kept in the run's backup folder. Afterwards
        the pair is marked as reconciled, so regular runs can follow.
        """
        self._run(account, reconcile=True)

    def sync_past_deletion_limit(self, account: CloudAccount) -> None:
        """One two-way run with ``bisync --force`` (D23), confirmed by the user.

        Only two-way runs delete, so only they can stop at the limit; for
        other accounts nothing is started. Files deleted here are moved to
        the run's backup folder, files deleted in Drive go to its trash.
        """
        self._run(account, force=True)

    def preview(self, account: CloudAccount, on_done: PreviewCallback) -> CancelPreview:
        """Dry-run the next run (``--dry-run``): what it would transfer.

        The same checks and the same command as the real run, holding the
        account's lock meanwhile. The status is left alone; rclone writes
        nothing but its ``*-dry`` listings. A problem found before rclone
        starts is reported to ``on_done`` at once.
        """
        prepared = self._prepare(account, reconcile=None)
        if isinstance(prepared, _Refusal):
            on_done(
                PreviewFailure(
                    prepared.message, sign_in_required=prepared.sign_in_required
                )
            )
            return lambda: None
        claimed = self._claim(prepared)
        if isinstance(claimed, _Refusal):
            on_done(PreviewFailure(claimed.message))
            return lambda: None

        towards = {DOWNLOAD: "local", UPLOAD: "online"}.get(prepared.operation)
        reader = DryRunReader(towards)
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
            if seen.sign_in_lost or any(
                map(is_authentication_failure, result.error_output)
            ):
                on_done(PreviewFailure(SIGN_IN_EXPIRED, sign_in_required=True))
            elif seen.offline:
                on_done(PreviewFailure(OFFLINE, offline=True))
            else:
                details = failure_detail(result.error_output)
                on_done(
                    PreviewFailure(f"The dry run did not complete. {details}".strip())
                )

        _log.info(
            "Previewing the Google Drive %s for %s", prepared.operation.name, account.id
        )
        handle = self._runner.start(
            replace(prepared.spec, arguments=(*prepared.spec.arguments, "--dry-run")),
            on_output=lambda line: seen.feed(line.text),
            on_finished=finished,
        )

        def cancel() -> None:
            nonlocal cancelled
            cancelled = True
            handle.stop(grace_period=self._stop_grace_period)

        return cancel

    def stop_sync(self, account: CloudAccount) -> None:
        """Ask a running transfer to stop; it is killed after a grace period."""
        run = self._runs.get(account.id)
        status = self.get_status(account)
        if run is None or not status.can_transition_to(SyncState.STOPPING):
            return
        self._book.set(status.transition_to(SyncState.STOPPING))
        _log.info("Stopping rclone for %s", account.id)
        grace = (
            self._two_way_stop_grace_period
            if run.workdir is not None
            else self._stop_grace_period
        )
        run.handle.stop(grace_period=grace)

    def _run(
        self, account: CloudAccount, *, reconcile: bool = False, force: bool = False
    ) -> None:
        status = self.get_status(account)
        if status.is_active:
            return
        self._book.set(status.transition_to(SyncState.STARTING))

        prepared = self._prepare(account, reconcile=reconcile, force=force)
        if isinstance(prepared, _Refusal):
            self._refuse(account, prepared)
            return
        claimed = self._claim(prepared)
        if isinstance(claimed, _Refusal):
            self._refuse(account, claimed)
            return
        if prepared.carries_check_file:
            # Copied to the other side by this run; checked from then on.
            try:
                ensure_access_check_file(account.sync_target.local_path)
            except OSError as error:
                claimed.release()
                self._refuse(
                    account, _Refusal(f"Could not create the check file: {error}")
                )
                return
        try:
            # Removed when rclone ends by itself; left by one that is killed.
            mark_run_started(
                prepared.files.config_file.parent, account.sync_target.local_path
            )
        except OSError as error:
            _log.warning("Could not note the run in progress: %s", error)
        operation = prepared.operation
        _log.info("Starting the Google Drive %s for %s", operation.name, account.id)
        self._book.set(self.get_status(account).transition_to(SyncState.SYNCING))
        handle = self._runner.start(
            prepared.spec,
            on_output=lambda line: self._on_output(account.id, line),
            on_finished=lambda result: self._on_finished(account.id, result),
        )
        self._runs[account.id] = _Run(
            handle,
            claimed,
            account,
            operation,
            prepared.backup_dir,
            prepared.workdir,
            prepared.sign_in,
            filters=prepared.filters,
            carries_check_file=prepared.carries_check_file,
            set_aside=self._set_aside.pop(account.id, None),
            state_dir=prepared.files.config_file.parent,
            transfers=TransferReader(
                {DOWNLOAD: "local", UPLOAD: "online"}.get(operation)
            ),
        )

    def _refuse(self, account: CloudAccount, refusal: _Refusal) -> None:
        self._book.fail(
            account.id,
            refusal.message,
            sign_in_required=refusal.sign_in_required,
            reconciliation_required=refusal.reconciliation_required,
        )

    def _prepare(
        self, account: CloudAccount, *, reconcile: bool | None, force: bool = False
    ) -> _Plan | _Refusal:
        """Check everything a run needs and build its command.

        ``reconcile`` None: the run that would come next (the first two-way
        run if it is still to be confirmed), for a preview.
        """
        direction = account.sync_target.direction
        two_way = direction is SyncDirection.BIDIRECTIONAL
        if reconcile is True and not two_way:
            return _Refusal(NOT_TWO_WAY)
        if force and not two_way:
            return _Refusal(NOTHING_TO_FORCE)

        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            reason = detection.info.unsupported_reason
            return _Refusal(reason or "rclone is missing or unsupported.")

        # Checked again here, not only in the wizard: the accounts file can
        # be edited by hand, and a download into ~/.config would overwrite
        # the settings of other programs.
        local_folder = account.sync_target.local_path
        if touches_private_data(local_folder, self._protected_folders):
            return _Refusal(
                "The local folder holds or is inside private settings and "
                "sign-in data, which must never be synchronized.",
            )

        try:
            self._config_store.write(account.id, settings_for(account))
            signed_in = self._config_store.has_token(account.id)
        except (OSError, ValueError) as error:
            return _Refusal(f"Could not write the configuration: {error}")

        if not signed_in:
            return _Refusal("This account is not signed in yet.", sign_in_required=True)

        if direction is not SyncDirection.DOWNLOAD_ONLY and not local_folder.is_dir():
            # An unmounted disk or a deleted folder: nothing to upload, and
            # rclone would only fail later with a vaguer message. A two-way
            # run would even download everything into a new, empty folder.
            return _Refusal(
                UPLOAD.missing_source.format(local=local_folder),
            )

        try:
            files = self._config_store.files(account.id)
        except OSError as error:
            # E.g. the keyring holding the configuration password is locked.
            return _Refusal(str(error))

        # Only the chosen folders (D29); None: everything, no filter at all.
        filters = rclone_filters(account.sync_target.selection)
        signature = filters_signature(filters)
        try:
            filters_file = self._config_store.write_filters(account.id, filters)
        except OSError as error:
            return _Refusal(f"Could not write the chosen folders: {error}")

        builder = GoogleDriveCommandBuilder(detection.executable)
        remote_folder = account.sync_target.remote_path
        workdir: Path | None = None
        sign_in: str | None = None
        if two_way:
            try:
                refresh_token = self._config_store.refresh_token(account.id)
                workdir = self._config_store.prepare_workdir(account.id)
            except (OSError, ValueError) as error:
                return _Refusal(f"Could not prepare the synchronization: {error}")
            if refresh_token is None:
                # Without it rclone cannot stay signed in, and the listings
                # could not be tied to this sign-in.
                return _Refusal(
                    "The Google sign-in of this account is incomplete. Sign in again.",
                    sign_in_required=True,
                )
            sign_in = sign_in_fingerprint(refresh_token)
            remote = remote_spec(remote_folder)
            reconciled = is_reconciled(
                workdir,
                local_folder,
                remote,
                sign_in,
                signature,
                account.sync_target.google_export_format.value,
            )
            if reconcile is None:
                reconcile = not reconciled
            if not reconcile and not reconciled:
                other_folders = reconciled_with_other_folders(
                    workdir, local_folder, remote, sign_in, signature
                )
                other_format = reconciled_with_other_export_format(
                    workdir,
                    local_folder,
                    remote,
                    sign_in,
                    account.sync_target.google_export_format.value,
                )
                reason = (
                    "Google document formats changed. A full comparison is required; "
                    "old exported files may be uploaded as separate files."
                    if other_format
                    else SELECTION_CHANGED
                    if other_folders
                    else RECONCILIATION_REQUIRED
                )
                return _Refusal(
                    reason,
                    reconciliation_required=True,
                )

        if direction is SyncDirection.UPLOAD_ONLY:
            operation = UPLOAD
        elif workdir is None:
            operation = DOWNLOAD
        else:
            operation = RECONCILE if reconcile else TWO_WAY
        backup_dir: Path | None = None
        carries_check_file = False
        try:
            if direction is SyncDirection.UPLOAD_ONLY:
                spec = builder.upload(
                    files, local_folder, remote_folder, filters_file=filters_file
                )
            else:
                backup_dir = new_backup_dir(
                    self._backup_root, account.id, self._clock()
                )
                if workdir is None:
                    spec = builder.download(
                        files,
                        remote_folder,
                        local_folder,
                        backup_dir,
                        filters_file=filters_file,
                    )
                else:
                    policy = BisyncPolicy(
                        max_delete_percent=account.deletion_limit,
                        conflict_resolution=RESOLUTION_FOR_POLICY[
                            account.sync_target.conflict_policy
                        ],
                    )
                    if reconcile:
                        carries_check_file = True
                        spec = builder.reconcile(
                            files,
                            local_folder,
                            remote_folder,
                            workdir=workdir,
                            local_backup_dir=backup_dir,
                            policy=policy,
                            filters_file=filters_file,
                        )
                    else:
                        carries_check_file = not access_check_ready(workdir)
                        spec = builder.bisync(
                            files,
                            local_folder,
                            remote_folder,
                            workdir=workdir,
                            local_backup_dir=backup_dir,
                            policy=policy,
                            check_access=not carries_check_file,
                            force=force,
                            filters_file=filters_file,
                        )
        except (OSError, ValueError) as error:
            return _Refusal(f"Could not prepare the {operation.name}: {error}")

        # All transfer directions and previews use the same Drive view.
        spec = replace(
            spec,
            arguments=(
                "--drive-export-formats",
                account.sync_target.google_export_format.rclone_formats,
                *spec.arguments,
            ),
        )
        return _Plan(
            spec=spec,
            files=files,
            operation=operation,
            backup_dir=backup_dir,
            workdir=workdir,
            sign_in=sign_in,
            carries_check_file=carries_check_file,
            filters=signature,
            account_id=account.id,
            local_folder=local_folder,
        )

    def _claim(self, prepared: _Plan) -> Lock | _Refusal:
        """Take the account's lock, unless another rclone works on it.

        Such an rclone uses the account's own configuration while this
        application holds the account's lock, so no living window of it
        owns the process: it was left running by one that ended unexpectedly
        and is asked to stop, as Stop would (D36). On SIGTERM rclone ends
        cleanly; the next run then finds the account free.
        """
        files, workdir = prepared.files, prepared.workdir
        try:
            lock = try_lock(files.config_file.parent / LOCK_FILE_NAME)
        except OSError as error:
            return _Refusal(f"Could not lock the account: {error}")
        if lock is None:
            return _Refusal(
                "This account is being synchronized by another CloudSync GUI window.",
            )

        # Checked while holding the account's lock, so no other window of
        # this application can start an rclone for the account meanwhile.
        try:
            processes: list[RunningProcess] | None = self._find_processes()
        except OSError as error:
            _log.warning("Could not list running rclone processes: %s", error)
            processes = None
        others = (
            transfers_using(files.config_file, processes)
            if processes is not None
            else []
        )
        if others:
            lock.release()
            for other in others:
                self._terminate(other.pid)
            return _Refusal(LEFT_RUNNING.format(pid=others[0].pid))
        if workdir is not None and processes is not None:
            # No bisync can be running on this account now: any lock file
            # left in its state is from a run that was killed or crashed.
            try:
                remove_stale_locks(workdir)
            except OSError as error:
                _log.warning("Could not remove a stale bisync lock: %s", error)
        if processes is not None:
            # Likewise, no rclone writes into the folder now.
            refusal = self._clear_interrupted_run(prepared)
            if refusal is not None:
                lock.release()
                return refusal
        return lock

    def _clear_interrupted_run(self, prepared: _Plan) -> _Refusal | None:
        """Set aside the unfinished downloads of a run that was killed (D36).

        Only the account's own folder is searched, and only after a run of
        the account did not end by itself.
        """
        state_dir = prepared.files.config_file.parent
        interrupted = interrupted_run(state_dir)
        folder = prepared.local_folder
        if interrupted is None or folder is None or prepared.account_id is None:
            return None
        if interrupted.local_folder in (None, folder) and folder.is_dir():
            backup_dir = new_backup_dir(
                self._backup_root, prepared.account_id, self._clock()
            )
            try:
                moved = set_aside_partials(folder, backup_dir)
            except OSError as error:
                _log.error("Could not set aside unfinished downloads: %s", error)
                return _Refusal(
                    "An interrupted run left unfinished downloads in the folder, "
                    f"and they could not be moved away: {error}"
                )
            if moved:
                self._set_aside[prepared.account_id] = (
                    f"An interrupted run had left {len(moved)} unfinished "
                    f"download(s) in the folder; they were moved to {backup_dir}."
                )
        try:
            mark_run_ended(state_dir)
        except OSError as error:
            _log.warning("Could not clear the note of the interrupted run: %s", error)
        return None

    def _on_output(self, account_id: AccountId, line: OutputLine) -> None:
        """Remember what the run reports: only its last lines reach the end."""
        run = self._runs.get(account_id)
        if run is None or line.stream is not OutputStream.STDERR:
            return
        if is_authentication_failure(line.text):
            run.sign_in_lost = True
        if is_network_failure(line.text):
            run.offline = True
        if is_rate_limited(line.text):
            run.rate_limited = True
        deletion = mass_deletion(line.text)
        if deletion is not None:
            run.mass_deletion = deletion
        skipped = unexportable_document_type(line.text)
        if skipped is not None:
            run.unexportable_type = skipped
        duplicate = duplicate_notice(line.text)
        if duplicate is not None and run.duplicate_path is None:
            run.duplicate_path = duplicate
        run.conflicts.feed(line.text)
        run.transfers.feed(line.text)
        progress = run.progress.feed(line.text)
        if progress is not None and self._on_progress is not None:
            self._on_progress(account_id, progress)
        if needs_resync(line.text):
            run.state_lost = True
        if lock_found(line.text):
            run.locked = True
        access = access_failure(line.text)
        if access is not None:
            run.access = access

    def _on_finished(self, account_id: AccountId, result: ProcessResult) -> None:
        run = self._runs.pop(account_id, None)
        if run is not None:
            if run.state_dir is not None and ended_by_itself(result):
                try:
                    mark_run_ended(run.state_dir)
                except OSError as error:
                    _log.warning("Could not clear the note of the run: %s", error)
            run.lock.release()
            # Whatever the outcome: the versions may already be renamed.
            self._report_conflicts(account_id, run)
            if self._on_progress is not None:
                self._on_progress(account_id, None)
        status = self._book.get(account_id)

        if result.succeeded:
            now = self._clock()
            if (
                run is not None
                and run.operation is RECONCILE
                and run.workdir is not None
                and run.sign_in is not None
            ):
                target = run.account.sync_target
                try:
                    mark_reconciled(
                        run.workdir,
                        target.local_path,
                        remote_spec(target.remote_path),
                        run.sign_in,
                        now,
                        run.filters,
                        target.google_export_format.value,
                    )
                except OSError as error:
                    _log.error("Could not record the reconciliation: %s", error)
                    self._book.set(
                        replace(
                            SyncStatus(account_id=account_id, last_sync_at=now),
                            state=SyncState.ERROR,
                            error_message=(
                                "The first two-way synchronization finished, but "
                                f"could not be recorded ({error}); it will be "
                                "asked for again."
                            ),
                        )
                    )
                    return
            if (
                run is not None
                and run.operation is TWO_WAY
                and run.carries_check_file
                and run.workdir is not None
            ):
                try:
                    mark_access_check_ready(run.workdir)
                except OSError as error:
                    _log.error("Could not record the check file: %s", error)
            warnings: list[str] = []
            if run is not None and run.set_aside is not None:
                warnings.append(run.set_aside)
            if run is not None and run.rate_limited:
                warnings.append(SLOWED_DOWN)
            if run is not None and run.unexportable_type:
                warnings.append(
                    "At least one Google document could not be exported "
                    f"({run.unexportable_type}); other items may also have "
                    "been skipped. "
                    "Check the account in Google Drive."
                )
            if run is not None and run.duplicate_path is not None:
                warnings.append(
                    (
                        f"Duplicate name ignored: {run.duplicate_path}. "
                        if run.duplicate_path
                        else "Duplicate entries found in a sync listing. "
                    )
                    + "Some files or folders may not have synchronized. "
                    "Check duplicates in Google Drive before continuing."
                )
            warning = " ".join(warnings) or None
            self._book.set(
                SyncStatus(
                    account_id=account_id,
                    last_sync_at=now,
                    warning_message=warning,
                    last_transfers=None if run is None else run.transfers.result(),
                )
            )
            return

        restore_error = self._restore(run)
        if result.exit_status is ExitStatus.STOPPED and restore_error is None:
            warning = (
                "A duplicate was reported before the run stopped. "
                "Check duplicates in Google Drive before continuing."
                if run is not None and run.duplicate_path is not None
                else None
            )
            self._book.set(
                SyncStatus(
                    account_id=account_id,
                    last_sync_at=status.last_sync_at,
                    warning_message=warning,
                    last_transfers=(
                        status.last_transfers if run is None else run.transfers.result()
                    ),
                )
            )
            return

        sign_in_required = (run is not None and run.sign_in_lost) or any(
            map(is_authentication_failure, result.error_output)
        )
        reconciliation_required = False
        deletion_limit_exceeded = False
        offline = (
            not sign_in_required and result.exit_status is not ExitStatus.STOPPED
        ) and (
            (run is not None and run.offline)
            or any(map(is_network_failure, result.error_output))
        )
        rate_limited = (
            not sign_in_required
            and not offline
            and result.exit_status is not ExitStatus.STOPPED
            and (
                (run is not None and run.rate_limited)
                or any(map(is_rate_limited, result.error_output))
            )
        )
        if sign_in_required:
            message = SIGN_IN_EXPIRED
        elif offline:
            message = OFFLINE
        elif rate_limited:
            message = RATE_LIMITED
            if self._uses_shared_client(account_id):
                message += SHARED_CLIENT_HINT
        elif run is not None and run.state_lost and run.workdir is not None:
            message = STATE_LOST
            reconciliation_required = True
            try:
                forget_reconciliation(run.workdir)
            except OSError as error:
                _log.error("Could not drop the reconciliation marker: %s", error)
        elif run is not None and run.locked:
            message = LOCKED_BY_EARLIER_RUN
        elif run is not None and run.access is not None:
            access = run.access
            if access.side_empty:
                template = (
                    FOLDER_EMPTY_HERE
                    if not access.found_locally
                    else FOLDER_EMPTY_ONLINE
                )
            elif not access.found_locally:
                template = CHECK_FILE_MISSING_HERE
            else:
                template = CHECK_FILE_MISSING_ONLINE
            message = template.format(
                file=ACCESS_CHECK_FILE,
                local=run.account.sync_target.local_path,
                remote=run.account.sync_target.remote_path,
            )
        elif run is not None and run.mass_deletion is not None:
            deletion = run.mass_deletion
            deletion_limit_exceeded = True
            message = MASS_DELETION.format(
                count=deletion.count,
                total=deletion.total,
                percent=deletion.percent,
                found=HERE if deletion.found_locally else ONLINE,
                other=ONLINE if deletion.found_locally else HERE,
            )
        elif result.exit_status is ExitStatus.STOPPED:
            message = "The synchronization was stopped."
        else:
            message = self._failure_message(run, result)
        if run is not None and run.duplicate_path is not None:
            message += (
                f" Duplicate name ignored: {run.duplicate_path}. "
                if run.duplicate_path
                else " Duplicate entries found in a sync listing. "
            ) + "Check duplicates in Google Drive before continuing."
        if restore_error is not None:
            message = f"{message} {restore_error}"
        if status.is_active:
            self._book.set(
                status.fail(
                    message,
                    sign_in_required=sign_in_required,
                    reconciliation_required=reconciliation_required,
                    deletion_limit_exceeded=deletion_limit_exceeded,
                    offline=offline,
                    rate_limited=rate_limited,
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
                    rate_limited=rate_limited,
                )
            )

    def _uses_shared_client(self, account_id: AccountId) -> bool:
        """Whether the account signs in with rclone's shared Google client."""
        try:
            return self._config_store.client(account_id) is None
        except (OSError, ValueError, CredentialStoreError) as error:
            _log.warning("Could not read the account's Google client: %s", error)
            return False

    def _report_conflicts(self, account_id: AccountId, run: _Run) -> None:
        found = run.conflicts.result()
        if not found:
            return
        _log.warning(
            "%d file(s) changed on both sides for %s: %s",
            len(found),
            account_id,
            ", ".join(str(conflict.path) for conflict in found),
        )
        if self._on_conflicts is None:
            return
        now = self._clock()
        self._on_conflicts(
            tuple(
                SyncConflict(
                    account_id=account_id,
                    path=conflict.path,
                    detected_at=now,
                    local_copy=conflict.local_version,
                    online_copy=conflict.online_version,
                )
                for conflict in found
            )
        )

    @staticmethod
    def _restore(run: _Run | None) -> str | None:
        """Bring back files an unfinished run moved away; why not, if it failed."""
        if run is None or run.backup_dir is None:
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
        elif run is None:
            reason = f"rclone exited with code {result.exit_code}."
        else:
            target = run.account.sync_target
            operation = run.operation
            missing = operation.missing_source.format(
                remote=target.remote_path, local=target.local_path
            )
            reason = _EXIT_REASONS.get(
                result.exit_code or 0,
                f"The {{operation}} failed (rclone exit code {result.exit_code}).",
            ).format(operation=operation.name, done=operation.done, missing=missing)
        details = failure_detail(result.error_output) or None
        return f"{reason} {details}" if details else reason

    def list_folders(
        self,
        account: CloudAccount,
        folder: PurePosixPath | None,
        on_done: FolderListCallback,
    ) -> CancelListing:
        """List one level of Drive folders with ``rclone lsjson --dirs-only``.

        Read-only; it may run while the account synchronizes. A problem
        found before rclone starts is reported to ``on_done`` at once.
        """
        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            on_done(FolderListingFailure("rclone is missing or unsupported."))
            return lambda: None
        try:
            if not self._config_store.has_token(account.id):
                on_done(
                    FolderListingFailure(
                        "This account is not signed in yet.", sign_in_required=True
                    )
                )
                return lambda: None
            files = self._config_store.files(account.id)
        except OSError as error:
            on_done(FolderListingFailure(str(error)))
            return lambda: None

        remote = account.sync_target.remote_path
        if folder is not None:
            remote = remote.joinpath(*folder.parts)
        stdout: list[str] = []
        cancelled = False

        def collect(line: OutputLine) -> None:
            if line.stream is OutputStream.STDOUT:
                stdout.append(line.text)

        def finished(result: ProcessResult) -> None:
            if cancelled:
                return
            if not result.succeeded:
                if any(map(is_authentication_failure, result.error_output)):
                    on_done(
                        FolderListingFailure(SIGN_IN_EXPIRED, sign_in_required=True)
                    )
                    return
                details = result.error_output[-1] if result.error_output else ""
                message = f"The Google Drive folders could not be listed. {details}"
                on_done(FolderListingFailure(message.strip()))
                return
            try:
                names = parse_folder_list_json("\n".join(stdout))
            except ValueError as error:
                on_done(FolderListingFailure(str(error)))
                return
            on_done(FolderListing(folder, names))

        spec = GoogleDriveCommandBuilder(detection.executable).list_folders(
            files, remote
        )
        handle = self._runner.start(spec, on_output=collect, on_finished=finished)

        def cancel() -> None:
            nonlocal cancelled
            cancelled = True
            handle.stop(grace_period=self._stop_grace_period)

        return cancel

    def check_compatibility(
        self, account: CloudAccount, on_done: CompatibilityCallback
    ) -> CancelCheck:
        """Look for unexportable documents and duplicate names (D31).

        Two read-only rclone runs, one after the other: Google's export
        formats, then a recursive listing of the chosen folders with every
        native document in it. It may run while the account synchronizes.
        A problem found before rclone starts is reported to ``on_done`` at
        once.
        """
        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            on_done(CompatibilityFailure("rclone is missing or unsupported."))
            return lambda: None
        try:
            if not self._config_store.has_token(account.id):
                on_done(
                    CompatibilityFailure(
                        "This account is not signed in yet.", sign_in_required=True
                    )
                )
                return lambda: None
            files = self._config_store.files(account.id)
        except OSError as error:
            on_done(CompatibilityFailure(str(error)))
            return lambda: None

        builder = GoogleDriveCommandBuilder(detection.executable)
        target = account.sync_target
        handle: ProcessHandle | None = None
        cancelled = False

        def failed(result: ProcessResult, what: str) -> CompatibilityFailure:
            if any(map(is_authentication_failure, result.error_output)):
                return CompatibilityFailure(SIGN_IN_EXPIRED, sign_in_required=True)
            details = result.error_output[-1] if result.error_output else ""
            return CompatibilityFailure(f"Could not read {what}. {details}".strip())

        def run(spec: ProcessSpec, then: Callable[[ProcessResult, str], None]) -> None:
            nonlocal handle
            stdout: list[str] = []

            def collect(line: OutputLine) -> None:
                if line.stream is OutputStream.STDOUT:
                    stdout.append(line.text)

            def finished(result: ProcessResult) -> None:
                if not cancelled:
                    then(result, "\n".join(stdout))

            handle = self._runner.start(spec, on_output=collect, on_finished=finished)

        def formats_read(result: ProcessResult, output: str) -> None:
            if not result.succeeded:
                on_done(failed(result, "Google's export formats"))
                return
            try:
                formats = parse_export_formats(output)
            except ValueError as error:
                on_done(CompatibilityFailure(str(error)))
                return

            def listed(result: ProcessResult, output: str) -> None:
                if not result.succeeded:
                    on_done(failed(result, "the Google Drive items"))
                    return
                try:
                    items = parse_listing(output)
                except ValueError as error:
                    on_done(CompatibilityFailure(str(error)))
                    return
                on_done(
                    drive_compatibility(items, formats, target.google_export_format)
                )

            run(
                builder.list_everything(
                    files, target.remote_path, filter_rules(target.selection)
                ),
                listed,
            )

        _log.info("Checking Google Drive compatibility for %s", account.id)
        run(builder.export_formats(files), formats_read)

        def cancel() -> None:
            nonlocal cancelled
            cancelled = True
            if handle is not None:
                handle.stop(grace_period=self._stop_grace_period)

        return cancel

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
