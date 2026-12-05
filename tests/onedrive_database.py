"""The OneDrive client's sync database, as tests need it."""

import sqlite3
from pathlib import Path

# Verbatim from the client v2.5.12 (src/itemdb.d), which creates it.
ITEM_TABLE = """CREATE TABLE item (
    driveId          TEXT NOT NULL,
    id               TEXT NOT NULL,
    name             TEXT NOT NULL,
    remoteName       TEXT,
    type             TEXT NOT NULL,
    eTag             TEXT,
    cTag             TEXT,
    mtime            TEXT NOT NULL,
    parentId         TEXT,
    quickXorHash     TEXT,
    sha256Hash       TEXT,
    remoteDriveId    TEXT,
    remoteParentId   TEXT,
    remoteId         TEXT,
    remoteType       TEXT,
    deltaLink        TEXT,
    syncStatus       TEXT,
    size             TEXT,
    relocDriveId     TEXT,
    relocParentId    TEXT,
    PRIMARY KEY (driveId, id),
    FOREIGN KEY (driveId, parentId)
    REFERENCES item (driveId, id)
    ON DELETE CASCADE
    ON UPDATE RESTRICT
)"""


def create_client_database(config_dir: Path) -> Path:
    """An ``items.sqlite3`` as the client leaves it after a run; its path."""
    config_dir.mkdir(parents=True, exist_ok=True)
    path = config_dir / "items.sqlite3"
    connection = sqlite3.connect(path)
    try:
        known = connection.execute(
            "SELECT count(*) FROM sqlite_master WHERE name = 'item'"
        ).fetchone()[0]
        if not known:
            connection.execute(ITEM_TABLE)
        connection.execute(
            "INSERT OR IGNORE INTO item (driveId, id, name, type, mtime) "
            "VALUES ('d1', 'root', 'root', 'root', '2026-11-25T10:00:00Z')"
        )
        connection.commit()
    finally:
        connection.close()
    return path
