"""The OneDrive folders read from the client's database, read-only (D27)."""

import hashlib
import sqlite3
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import FolderListing, FolderListingFailure
from cloudsync_gui.infrastructure.providers.onedrive.remote_folders import (
    NOT_SYNCHRONIZED_YET,
    list_known_folders,
)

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

DRIVE = "d1"
SHARED_DRIVE = "d2"
P = PurePosixPath


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.connection = sqlite3.connect(path)
        self.connection.execute("PRAGMA journal_mode = WAL")  # as the client
        self.connection.execute(ITEM_TABLE)

    def add(
        self,
        item_id: str,
        name: str,
        item_type: str,
        parent: str | None,
        *,
        drive: str = DRIVE,
        remote: tuple[str, str] | None = None,
    ) -> None:
        self.connection.execute(
            "INSERT INTO item (driveId, id, name, type, mtime, parentId, "
            "remoteDriveId, remoteId) VALUES (?, ?, ?, ?, '2026-11-30', ?, ?, ?)",
            (drive, item_id, name, item_type, parent, *(remote or (None, None))),
        )
        self.connection.commit()


@pytest.fixture
def database(tmp_path: Path) -> Iterator[Database]:
    """An account as the client stores it: a root, folders, files, a shared
    folder and a shared file (shortcuts of type remote)."""
    db = Database(tmp_path / "items.sqlite3")
    db.add("root", "root", "root", None)
    db.add("docs", "Documents", "dir", "root")
    db.add("inv", "Invoices", "dir", "docs")
    db.add("old", "2023", "dir", "inv")
    db.add("photos", "photos", "dir", "root")
    db.add("note", "notes.txt", "file", "root")
    db.add("report", "report.pdf", "file", "docs")
    db.add("link", "Team", "remote", "root", remote=(SHARED_DRIVE, "team"))
    db.add("team", "Team", "dir", None, drive=SHARED_DRIVE)
    db.add("plan", "Plans", "dir", "team", drive=SHARED_DRIVE)
    db.add("flink", "budget.xlsx", "remote", "root", remote=(SHARED_DRIVE, "f"))
    db.add("f", "budget.xlsx", "file", None, drive=SHARED_DRIVE)
    yield db
    db.connection.close()


def listing(db: Database, folder: str | None) -> FolderListing:
    result = list_known_folders(db.path, None if folder is None else P(folder))
    assert isinstance(result, FolderListing), result
    return result


def test_the_root_lists_folders_and_shared_folders_only(database: Database) -> None:
    # Sorted as people read them; files and shared files are left out.
    assert listing(database, None).names == ("Documents", "photos", "Team")


def test_sub_folders_are_reached_by_their_path(database: Database) -> None:
    assert listing(database, "Documents").names == ("Invoices",)
    assert listing(database, "Documents/Invoices").names == ("2023",)
    assert listing(database, "Documents/Invoices/2023").names == ()


def test_a_shared_folder_is_opened_in_its_own_drive(database: Database) -> None:
    assert listing(database, "Team").names == ("Plans",)


@pytest.mark.parametrize("folder", ["Music", "notes.txt", "documents", "budget.xlsx"])
def test_unknown_folders_are_reported(database: Database, folder: str) -> None:
    result = list_known_folders(database.path, P(folder))
    assert isinstance(result, FolderListingFailure)
    assert "not known" in result.message


def test_before_the_first_synchronization(tmp_path: Path) -> None:
    result = list_known_folders(tmp_path / "items.sqlite3", None)
    assert result == FolderListingFailure(NOT_SYNCHRONIZED_YET)
    assert not (tmp_path / "items.sqlite3").exists()  # never created


def test_the_database_is_never_changed(database: Database) -> None:
    database.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    before = hashlib.sha256(database.path.read_bytes()).hexdigest()
    listing(database, None)
    listing(database, "Team")
    assert hashlib.sha256(database.path.read_bytes()).hexdigest() == before


def test_it_can_be_read_while_the_client_writes(database: Database) -> None:
    database.connection.execute("BEGIN IMMEDIATE")
    database.connection.execute(
        "INSERT INTO item (driveId, id, name, type, mtime, parentId) "
        "VALUES (?, 'new', 'New', 'dir', 'x', 'root')",
        (DRIVE,),
    )
    # Not committed yet: the last committed state is listed.
    assert "New" not in listing(database, None).names
    database.connection.commit()
    assert "New" in listing(database, None).names


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ("UPDATE item SET type = 'folder' WHERE id = 'docs'", "unknown item types"),
        ("DELETE FROM item WHERE type = 'root'", "no root"),
        (
            "INSERT INTO item (driveId, id, name, type, mtime) "
            "VALUES ('d3', 'r3', 'root', 'root', 'x')",
            "several drives",
        ),
    ],
)
def test_anything_unexpected_is_reported_not_guessed(
    database: Database, change: str, reason: str
) -> None:
    database.connection.execute("PRAGMA foreign_keys = OFF")
    database.connection.execute(change)
    database.connection.commit()
    result = list_known_folders(database.path, None)
    assert isinstance(result, FolderListingFailure)
    assert reason in result.message


def test_another_layout_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "items.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE item (id TEXT, name TEXT)")
    result = list_known_folders(path, None)
    assert isinstance(result, FolderListingFailure)
    assert "missing columns" in result.message


def test_a_damaged_file_is_reported(tmp_path: Path) -> None:
    path = tmp_path / "items.sqlite3"
    path.write_bytes(b"not a database at all" * 100)
    result = list_known_folders(path, None)
    assert isinstance(result, FolderListingFailure)
    assert "could not be read" in result.message
