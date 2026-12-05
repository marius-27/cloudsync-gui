"""Private SQLite storage for synchronization activity."""

import os
import sqlite3
import stat
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from cloudsync_gui.domain.contracts.activity_repository import ActivityRepository
from cloudsync_gui.domain.models.account import AccountId
from cloudsync_gui.domain.models.activity import SYNC_COMPLETED, ActivityEvent
from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.infrastructure.locations import application_directories
from cloudsync_gui.infrastructure.logs.redaction import redact
from cloudsync_gui.infrastructure.permissions import (
    PRIVATE_FILE_MODE,
    InsecureLocationError,
    make_private_directory,
)


def default_activity_file() -> Path:
    return application_directories()[1] / "activity.sqlite3"


class SqliteActivityRepository(ActivityRepository):
    """Store events in a local private database, without retaining connections."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_activity_file()
        make_private_directory(self._path.parent, private_from=self._path.parent)
        fd = os.open(
            self._path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, PRIVATE_FILE_MODE
        )
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                raise InsecureLocationError(f"Unsafe activity database: {self._path}")
            os.fchmod(fd, PRIVATE_FILE_MODE)
        finally:
            os.close(fd)
        with closing(sqlite3.connect(self._path)) as connection, connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError(f"Unsupported activity database version: {version}")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS activity ("
                "id INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, "
                "account_id TEXT NOT NULL, provider TEXT NOT NULL, "
                "kind TEXT NOT NULL, message TEXT NOT NULL)"
            )
            connection.execute(
                "CREATE INDEX IF NOT EXISTS activity_provider_id "
                "ON activity(provider, id)"
            )
            connection.execute("PRAGMA user_version = 1")

    def append(self, event: ActivityEvent) -> None:
        with closing(sqlite3.connect(self._path)) as connection, connection:
            connection.execute(
                "INSERT INTO activity "
                "(occurred_at, account_id, provider, kind, message) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    event.occurred_at.astimezone(UTC).isoformat(),
                    event.account_id,
                    event.provider.value,
                    redact(event.kind),
                    redact(event.message),
                ),
            )

    def recent(
        self, *, limit: int = 100, provider: ProviderType | None = None
    ) -> list[ActivityEvent]:
        if limit < 1:
            raise ValueError("limit must be positive")
        with closing(sqlite3.connect(self._path)) as connection:
            if provider is None:
                rows = connection.execute(
                    "SELECT occurred_at, account_id, provider, kind, message "
                    "FROM activity ORDER BY id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = connection.execute(
                    "SELECT occurred_at, account_id, provider, kind, message "
                    "FROM activity WHERE provider = ? ORDER BY id DESC LIMIT ?",
                    (provider.value, limit),
                ).fetchall()
        return [
            ActivityEvent(
                occurred_at=datetime.fromisoformat(time),
                account_id=AccountId(account),
                provider=ProviderType(provider),
                kind=kind,
                message=message,
            )
            for time, account, provider, kind, message in rows
        ]

    def last_completed(self) -> dict[AccountId, datetime]:
        # The newest row per account: rows are written in the order they
        # happen, one at a time (ActivityWriter).
        with closing(sqlite3.connect(self._path)) as connection:
            rows = connection.execute(
                "SELECT account_id, occurred_at FROM activity WHERE id IN "
                "(SELECT MAX(id) FROM activity WHERE kind = ? GROUP BY account_id)",
                (SYNC_COMPLETED,),
            ).fetchall()
        return {
            AccountId(account): datetime.fromisoformat(time) for account, time in rows
        }
