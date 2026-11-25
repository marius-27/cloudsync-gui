"""The Google Drive implementation of the CloudProvider contract."""

from collections.abc import Callable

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
from cloudsync_gui.infrastructure.processes import (
    OutputLine,
    OutputStream,
    ProcessResult,
    ProcessRunner,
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
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    is_authentication_failure,
)
from cloudsync_gui.infrastructure.providers.google_drive.storage import (
    StorageResult,
    parse_about_json,
)

type Detector = Callable[[], RcloneDetection]
type StatusListener = Callable[[SyncStatus], None]
type StorageCallback = Callable[[StorageResult], None]

SIGN_IN_EXPIRED = (
    "The Google sign-in of this account has expired or was revoked. Sign in again."
)

SYNC_NOT_AVAILABLE = (
    "Google Drive synchronization is not available in this version yet."
)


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


class GoogleDriveProvider(CloudProvider):
    """Runs rclone for Google Drive accounts.

    rclone has no continuous monitor mode like the OneDrive client: every
    operation is a short run. Two-way synchronization with ``rclone bisync``
    and the scheduler that repeats it come in later stages; until then,
    ``start_sync`` checks everything it can and then explains that
    synchronization is not available yet, instead of pretending to sync.
    """

    def __init__(
        self,
        runner: ProcessRunner,
        config_store: RcloneConfigStore,
        *,
        detect: Detector = detect_rclone,
        on_status_changed: StatusListener | None = None,
    ) -> None:
        self._runner = runner
        self._config_store = config_store
        self._detect = detect
        self._detection: RcloneDetection | None = None
        self._on_status_changed = on_status_changed
        self._statuses: dict[AccountId, SyncStatus] = {}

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
        return self._statuses.get(account.id, SyncStatus(account_id=account.id))

    def start_sync(self, account: CloudAccount) -> None:
        """Prepare the account and report why synchronization cannot run yet.

        Every precondition a real run will need is already checked here, in
        the same order, so the error the user sees is the most useful one.
        """
        status = self.get_status(account)
        if status.is_active:
            return
        self._set(status.transition_to(SyncState.STARTING))

        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            reason = detection.info.unsupported_reason
            self._fail(account.id, reason or "rclone is missing or unsupported.")
            return

        try:
            self._config_store.write(account.id, settings_for(account))
            signed_in = self._config_store.has_token(account.id)
        except (OSError, ValueError) as error:
            self._fail(account.id, f"Could not write the configuration: {error}")
            return

        if not signed_in:
            self._fail(
                account.id, "This account is not signed in yet.", sign_in_required=True
            )
            return

        self._fail(account.id, SYNC_NOT_AVAILABLE)

    def sync_now(self, account: CloudAccount) -> None:
        """The same checks as :meth:`start_sync`, and the same honest answer:
        a Google Drive synchronization (``rclone bisync``) comes later."""
        self.start_sync(account)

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

    def stop_sync(self, account: CloudAccount) -> None:
        """Nothing runs continuously yet, so there is nothing to stop."""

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

    def _detection_result(self) -> RcloneDetection:
        if self._detection is None:
            self._detection = self._detect()
        return self._detection
