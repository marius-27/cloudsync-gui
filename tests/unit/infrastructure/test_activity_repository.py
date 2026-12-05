"""The activity database persists private, sanitized account events."""

import sqlite3
import stat
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.account import AccountId
from cloudsync_gui.domain.models.activity import ActivityEvent
from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.infrastructure.logs import forget_known_secrets, remember_secret
from cloudsync_gui.infrastructure.persistence.activity import SqliteActivityRepository


def event(message: str = "Completed") -> ActivityEvent:
    return ActivityEvent(
        occurred_at=datetime(2026, 12, 1, 14, tzinfo=timezone(timedelta(hours=2))),
        account_id=AccountId("account-1"),
        provider=ProviderType.GOOGLE_DRIVE,
        kind="sync.finished",
        message=message,
    )


def test_events_survive_reopening_and_are_ordered_by_insertion(tmp_path: Path) -> None:
    path = tmp_path / "private" / "activity.sqlite3"
    repository = SqliteActivityRepository(path)
    repository.append(event("First"))
    repository.append(event("Second"))
    events = SqliteActivityRepository(path).recent(limit=1)
    assert len(events) == 1
    assert events[0].message == "Second"
    assert events[0].occurred_at == datetime(2026, 12, 1, 12, tzinfo=UTC)
    assert events[0].account_id == "account-1"
    assert events[0].provider is ProviderType.GOOGLE_DRIVE
    assert len(repository.recent()) == 2
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    with pytest.raises(ValueError):
        repository.recent(limit=0)


def test_sensitive_messages_are_sanitized_before_persistence(tmp_path: Path) -> None:
    secret = "unique-secret-1234"
    remember_secret(secret)
    try:
        path = tmp_path / "activity.sqlite3"
        repository = SqliteActivityRepository(path)
        repository.append(event(f"Token: {secret}"))
        assert secret not in repository.recent()[0].message
        assert secret.encode() not in path.read_bytes()
    finally:
        forget_known_secrets()


def test_rejects_symlink_and_unknown_schema(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.write_text("untouched")
    link = tmp_path / "link"
    link.symlink_to(target)
    with pytest.raises(OSError):
        SqliteActivityRepository(link)
    assert target.read_text() == "untouched"
    path = tmp_path / "future.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA user_version = 2")
    with pytest.raises(ValueError, match="version"):
        SqliteActivityRepository(path)


def test_rejects_naive_time_and_empty_fields() -> None:
    with pytest.raises(DomainValidationError):
        ActivityEvent(
            occurred_at=datetime(2026, 1, 1),
            account_id=AccountId("account-1"),
            provider=ProviderType.ONEDRIVE,
            kind="sync",
            message="Completed",
        )
    with pytest.raises(DomainValidationError):
        event(" ")


def test_provider_filter_is_applied_before_limit(tmp_path: Path) -> None:
    repository = SqliteActivityRepository(tmp_path / "activity.sqlite3")
    repository.append(replace(event("OneDrive"), provider=ProviderType.ONEDRIVE))
    for index in range(101):
        repository.append(event(f"Google {index}"))
    assert [
        item.message for item in repository.recent(provider=ProviderType.ONEDRIVE)
    ] == ["OneDrive"]
    assert len(repository.recent(provider=ProviderType.GOOGLE_DRIVE)) == 100


def test_last_completed_is_the_newest_completed_run_per_account(
    tmp_path: Path,
) -> None:
    path = tmp_path / "activity.sqlite3"
    repository = SqliteActivityRepository(path)
    assert repository.last_completed() == {}
    at = datetime(2026, 12, 5, 9, tzinfo=UTC)
    for minutes, account, kind in [
        (0, "account-1", "sync.completed"),
        (10, "account-1", "sync.completed"),
        (20, "account-1", "sync.started"),
        (30, "account-1", "sync.failed"),
        (5, "account-2", "sync.completed"),
        (40, "account-3", "sync.started"),
    ]:
        repository.append(
            replace(
                event(),
                occurred_at=at + timedelta(minutes=minutes),
                account_id=AccountId(account),
                kind=kind,
            )
        )
    assert SqliteActivityRepository(path).last_completed() == {
        AccountId("account-1"): at + timedelta(minutes=10),
        AccountId("account-2"): at + timedelta(minutes=5),
    }
