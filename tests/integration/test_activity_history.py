"""Synchronization reports survive persistence and reach the history view."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from pytestqt.qtbot import QtBot

from cloudsync_gui.application.activity import ActivityRecorder
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncState,
    SyncStatus,
    TransferSummary,
)
from cloudsync_gui.infrastructure.logs import forget_known_secrets, remember_secret
from cloudsync_gui.infrastructure.persistence.activity import SqliteActivityRepository
from cloudsync_gui.infrastructure.persistence.activity_writer import ActivityWriter
from cloudsync_gui.presentation.views.activity import ActivityPage, HistoryResult

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def test_activity_survives_restart_and_filters_by_provider(
    qtbot: QtBot,
    tmp_path: Path,
    onedrive_account: CloudAccount,
    google_account: CloudAccount,
) -> None:
    path = tmp_path / "private" / "activity.sqlite3"
    accounts = {account.id: account for account in (onedrive_account, google_account)}
    profiles = [
        AccountProfile(account=account, created_at=NOW) for account in accounts.values()
    ]
    writer = ActivityWriter(lambda: SqliteActivityRepository(path))
    recorder = ActivityRecorder(accounts.get, writer.record, lambda: NOW)
    secret = "unique-test-secret"
    remember_secret(secret)
    try:
        recorder.on_status(
            SyncStatus(account_id=google_account.id, state=SyncState.STARTING)
        )
        recorder.on_status(
            SyncStatus(account_id=onedrive_account.id, state=SyncState.STARTING)
        )
        recorder.on_status(
            SyncStatus(
                account_id=google_account.id,
                last_sync_at=NOW,
                last_transfers=TransferSummary(uploaded=2),
                warning_message=f"Skipped item; token={secret}",
            )
        )
        failure = SyncStatus(
            account_id=onedrive_account.id,
            state=SyncState.ERROR,
            error_message="Network unavailable",
        )
        recorder.on_status(failure)
        recorder.on_status(failure)
        writer.close()

        reopened = SqliteActivityRepository(path)
        all_events = reopened.recent()
        assert [event.kind for event in all_events] == [
            "sync.failed",
            "sync.warning",
            "sync.completed",
            "sync.started",
            "sync.started",
        ]
        assert secret not in path.read_bytes().decode("utf-8", errors="replace")
        assert "***" in all_events[1].message
        assert "2 uploaded" in all_events[2].message

        def load(
            provider: ProviderType | None, done: Callable[[HistoryResult], None]
        ) -> None:
            done(SqliteActivityRepository(path).recent(provider=provider))

        page = ActivityPage(load, lambda: profiles)
        qtbot.addWidget(page)
        page.refresh()
        assert page.table.rowCount() == 5
        page.provider_filter.setCurrentIndex(1)
        assert page.table.rowCount() == 2
        item = page.table.item(0, 3)
        assert item is not None and item.text() == "Network unavailable"
        page.provider_filter.setCurrentIndex(2)
        assert page.table.rowCount() == 3
        item = page.table.item(1, 3)
        assert item is not None and "2 uploaded" in item.text()
    finally:
        writer.close()
        forget_known_secrets()
