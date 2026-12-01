"""Record real status transitions without repeating unchanged reports."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cloudsync_gui.application.activity import ActivityRecorder
from cloudsync_gui.domain.models import (
    CloudAccount,
    SyncState,
    SyncStatus,
    TransferSummary,
)
from cloudsync_gui.domain.models.activity import ActivityEvent
from cloudsync_gui.infrastructure.persistence.activity import SqliteActivityRepository
from cloudsync_gui.infrastructure.persistence.activity_writer import ActivityWriter

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def test_records_distinct_status_changes_and_transfer_counts(
    google_account: CloudAccount,
) -> None:
    events: list[ActivityEvent] = []
    recorder = ActivityRecorder(lambda _: google_account, events.append, lambda: NOW)
    status = SyncStatus(account_id=google_account.id, state=SyncState.STARTING)
    recorder.on_status(status)
    recorder.on_status(status)
    status = replace(status, state=SyncState.SYNCING)
    recorder.on_status(status)
    status = replace(
        status,
        state=SyncState.STOPPED,
        last_sync_at=NOW,
        last_transfers=TransferSummary(uploaded=2, downloaded=1, bytes_transferred=42),
        warning_message="Skipped document",
    )
    recorder.on_status(status)
    recorder.on_status(status)
    recorder.on_status(replace(status, state=SyncState.STARTING))
    recorder.on_status(
        replace(
            status,
            state=SyncState.ERROR,
            error_message="Network unavailable",
        )
    )
    assert [item.kind for item in events] == [
        "sync.started",
        "sync.completed",
        "sync.warning",
        "sync.started",
        "sync.failed",
    ]
    assert "2 uploaded, 1 downloaded" in events[1].message
    assert "42 bytes" in events[1].message
    assert all(item.provider == google_account.provider for item in events)


def test_continuous_cycles_and_stop(onedrive_account: CloudAccount) -> None:
    events: list[ActivityEvent] = []
    recorder = ActivityRecorder(lambda _: onedrive_account, events.append, lambda: NOW)
    status = SyncStatus(account_id=onedrive_account.id, state=SyncState.SYNCING)
    recorder.on_status(status)
    status = replace(status, state=SyncState.IDLE, last_sync_at=NOW)
    recorder.on_status(status)
    recorder.on_status(replace(status, state=SyncState.SYNCING))
    status = replace(status, last_sync_at=NOW + timedelta(seconds=1))
    recorder.on_status(status)
    recorder.on_status(replace(status, state=SyncState.STOPPED))
    assert [event.kind for event in events] == [
        "sync.completed",
        "sync.completed",
        "sync.stopped",
    ]


def test_writer_flushes_in_order(tmp_path: Path, google_account: CloudAccount) -> None:
    path = tmp_path / "activity.sqlite3"
    repository = SqliteActivityRepository(path)
    writer = ActivityWriter(lambda: repository)
    first = ActivityEvent(
        occurred_at=NOW,
        account_id=google_account.id,
        provider=google_account.provider,
        kind="sync.started",
        message="Started",
    )
    writer.record(first)
    writer.record(replace(first, kind="sync.completed", message="Completed"))
    writer.close()
    assert [event.kind for event in repository.recent()] == [
        "sync.completed",
        "sync.started",
    ]


def test_writer_recovers_after_storage_failure(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    repository = SqliteActivityRepository(tmp_path / "activity.sqlite3")
    attempts = 0

    def factory() -> SqliteActivityRepository:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OSError("temporarily unavailable")
        return repository

    writer = ActivityWriter(factory)
    event = ActivityEvent(
        occurred_at=NOW,
        account_id=google_account.id,
        provider=google_account.provider,
        kind="sync.started",
        message="Started",
    )
    writer.record(event)
    writer.record(replace(event, kind="sync.completed"))
    writer.close()
    assert [item.kind for item in repository.recent()] == ["sync.completed"]
