"""The OneDrive implementation of the CloudProvider contract (Adapter Pattern)."""

from collections.abc import Callable
from dataclasses import replace

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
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

TOKEN_FILE_NAME = "refresh_token"
"""Written by the client into the config directory after a successful login."""

type Detector = Callable[[], ClientDetection]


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
    ) -> None:
        self._runner = runner
        self._config_store = config_store
        self._detect = detect
        self._detection: ClientDetection | None = None
        self._statuses: dict[AccountId, SyncStatus] = {}
        self._processes: dict[AccountId, ProcessHandle] = {}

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
        status = self.get_status(account)
        if status.is_active:
            return
        self._set(status.transition_to(SyncState.STARTING))

        detection = self._detection_result()
        if detection.executable is None or not detection.info.usable:
            self._fail(account.id, "The OneDrive client is missing or unsupported.")
            return

        try:
            written = self._config_store.write(
                account.id, OneDriveConfig.for_account(account)
            )
        except (OSError, ValueError) as error:
            self._fail(account.id, f"Could not write the configuration: {error}")
            return

        if written.resync_required:
            self._fail(
                account.id,
                "The local folder changed since the last sync. A full resync is "
                "needed and must be confirmed before it can run.",
            )
            return
        if not (written.config_dir / TOKEN_FILE_NAME).exists():
            # Starting the client now would make it wait for an interactive
            # login on a terminal the user cannot see.
            self._fail(account.id, "This account is not signed in yet.")
            return

        spec = OneDriveCommandBuilder(detection.executable).monitor(written.config_dir)
        self._processes[account.id] = self._runner.start(
            spec,
            on_finished=lambda result: self._on_finished(account.id, result),
        )

    def stop_sync(self, account: CloudAccount) -> None:
        handle = self._processes.get(account.id)
        status = self.get_status(account)
        if handle is None or not status.can_transition_to(SyncState.STOPPING):
            return
        self._set(status.transition_to(SyncState.STOPPING))
        handle.stop()

    def _on_finished(self, account_id: AccountId, result: ProcessResult) -> None:
        self._processes.pop(account_id, None)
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
        if status.is_active:
            self._set(status.fail(message))
        else:
            self._set(replace(status, state=SyncState.ERROR, error_message=message))

    def _fail(self, account_id: AccountId, message: str) -> None:
        self._set(self._statuses[account_id].fail(message))

    def _set(self, status: SyncStatus) -> None:
        self._statuses[status.account_id] = status

    def _detection_result(self) -> ClientDetection:
        if self._detection is None:
            self._detection = self._detect()
        return self._detection
