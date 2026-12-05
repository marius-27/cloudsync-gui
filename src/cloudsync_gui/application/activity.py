"""Turn synchronization status changes into account activity events."""

from collections.abc import Callable
from datetime import datetime

from cloudsync_gui.domain.models import AccountId, CloudAccount, SyncState, SyncStatus
from cloudsync_gui.domain.models.activity import SYNC_COMPLETED, ActivityEvent


class ActivityRecorder:
    """Record meaningful changes once, including completed transfer summaries."""

    def __init__(
        self,
        account_of: Callable[[AccountId], CloudAccount | None],
        record: Callable[[ActivityEvent], None],
        clock: Callable[[], datetime],
    ) -> None:
        self._account_of = account_of
        self._record = record
        self._clock = clock
        self._previous: dict[AccountId, SyncStatus] = {}

    def on_status(self, status: SyncStatus) -> None:
        account = self._account_of(status.account_id)
        if account is None:
            self._previous.pop(status.account_id, None)
            return
        previous = self._previous.get(status.account_id)
        self._previous[status.account_id] = status

        def emit(kind: str, message: str) -> None:
            self._record(
                ActivityEvent(
                    occurred_at=self._clock(),
                    account_id=account.id,
                    provider=account.provider,
                    kind=kind,
                    message=message,
                )
            )

        if status.state is SyncState.STARTING and (
            previous is None or previous.state is not SyncState.STARTING
        ):
            emit("sync.started", "Synchronization started")
        if (
            status.state in (SyncState.IDLE, SyncState.STOPPED)
            and status.last_sync_at is not None
            and (previous is None or status.last_sync_at != previous.last_sync_at)
        ):
            message = "Synchronization completed"
            transfers = status.last_transfers
            if transfers is not None:
                message += (
                    f": {transfers.uploaded} uploaded, "
                    f"{transfers.downloaded} downloaded, "
                    f"{transfers.deleted_locally} deleted locally, "
                    f"{transfers.deleted_online} deleted online"
                )
                if transfers.bytes_transferred is not None:
                    message += f", {transfers.bytes_transferred} bytes transferred"
            emit(SYNC_COMPLETED, message)
        if status.state is SyncState.ERROR and (
            previous is None
            or previous.state is not SyncState.ERROR
            or previous.error_message != status.error_message
        ):
            emit("sync.failed", status.error_message or "Synchronization failed")
        if status.warning_message and (
            previous is None or status.warning_message != previous.warning_message
        ):
            emit("sync.warning", status.warning_message)
        if (
            status.state is SyncState.STOPPED
            and previous is not None
            and previous.is_active
            and status.last_sync_at == previous.last_sync_at
        ):
            emit("sync.stopped", "Synchronization stopped")
