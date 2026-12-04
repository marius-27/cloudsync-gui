"""A OneDrive account whose client database is missing or damaged (D36).

The client v2.5.12 keeps its record of what it synchronized in
``items.sqlite3``. Without it, a two-way run silently merges both sides
again, as a first run does: files deleted on one side come back. A damaged
one stops every run, ``--resync`` included. A missing record of a two-way
account therefore needs the user's confirmation again, and a damaged one is
set aside (never deleted) and then treated as missing.
"""

import os
import shutil
import sqlite3
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import (
    PreviewFailure,
    SyncDirection,
    SyncPreview,
    SyncState,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.onedrive import database as database_module
from cloudsync_gui.infrastructure.providers.onedrive import provider as provider_module
from cloudsync_gui.infrastructure.providers.onedrive.config import DATABASE_FILE_NAME
from cloudsync_gui.infrastructure.providers.onedrive.database import (
    DatabaseHealth,
    check_database,
    set_aside,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    is_database_damaged,
    is_resync_request,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    FIRST_TWO_WAY_REQUIRED,
    RECORD_DAMAGED_TWO_WAY,
    RECORD_LOST,
    RECORD_REBUILT,
    RESYNC_REQUIRED,
    SIGN_IN_EXPIRED,
)
from tests.onedrive_database import create_client_database
from tests.unit.infrastructure.onedrive.test_provider import Harness

OK = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
FAILED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1)

# Verbatim from the client v2.5.12 (src/itemdb.d).
CORRUPT = (
    "The database file appears to be corrupt. This could be due to incomplete "
    "or failed writes, hardware issues, or unexpected interruptions during "
    "database operations."
)
NOT_A_DATABASE = (
    "The database file that attempted to be opened does not appear to be a "
    "valid SQLite database, or it may have been corrupted to a point where "
    "it's no longer recognisable."
)
SCHEMA_MISMATCH = (
    "FATAL: The local item database schema does not match the schema expected "
    "by this version of the application."
)
SCHEMA_RESYNC = "A --resync is required to rebuild the local item database."
MALFORMED = (
    "A database statement execution error occurred: database disk image is malformed"
)
NOT_A_DATABASE_LATER = (
    "A database statement execution error occurred: file is not a database"
)
DISK_FULL = "A database statement execution error occurred: database or disk is full"


def database_of(harness: Harness) -> Path:
    return harness.store.config_dir(harness.account.id) / DATABASE_FILE_NAME


def two_way_ready(harness: Harness) -> bool:
    return harness.store.is_two_way_ready(
        harness.account.id, harness.account.sync_target.local_path
    )


def one_way(harness: Harness) -> None:
    target = replace(harness.account.sync_target, direction=SyncDirection.DOWNLOAD_ONLY)
    harness.account = replace(harness.account, sync_target=target)


def damage(path: Path) -> None:
    """Overwrite the page holding the ``item`` table, as a failing disk could."""
    with path.open("r+b") as file:
        file.seek(4096)
        file.write(b"\xff" * 4096)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    """A two-way account past its confirmed first run, with its database."""
    harness = Harness(tmp_path)
    harness.sign_in()
    return harness


@pytest.fixture
def unwritable(tmp_path: Path) -> Iterator[Path]:
    """A directory whose entries cannot be renamed, restored afterwards."""
    yield tmp_path
    for directory, _, _ in os.walk(tmp_path):
        Path(directory).chmod(0o700)


# --- is the database usable? ------------------------------------------------------


def test_a_database_left_by_the_client_is_usable(tmp_path: Path) -> None:
    assert check_database(create_client_database(tmp_path)) is DatabaseHealth.USABLE


def test_no_database_or_an_empty_one_is_absent(tmp_path: Path) -> None:
    assert check_database(tmp_path / DATABASE_FILE_NAME) is DatabaseHealth.ABSENT
    empty = tmp_path / "empty.sqlite3"
    empty.touch()
    # The client creates its table in an empty file, as in a missing one.
    assert check_database(empty) is DatabaseHealth.ABSENT
    assert empty.stat().st_size == 0  # checking it wrote nothing


@pytest.mark.parametrize(
    "spoil",
    [
        lambda path: path.write_text("synchronized before"),
        damage,
        lambda path: path.write_bytes(b"\0" * 100 + path.read_bytes()[100:]),
    ],
    ids=["not a database", "damaged table", "damaged header"],
)
def test_a_damaged_database_is_recognized(tmp_path: Path, spoil: object) -> None:
    path = create_client_database(tmp_path)
    assert callable(spoil)
    spoil(path)
    assert check_database(path) is DatabaseHealth.DAMAGED


def test_a_directory_in_its_place_is_damage(tmp_path: Path) -> None:
    (tmp_path / DATABASE_FILE_NAME).mkdir()
    assert check_database(tmp_path / DATABASE_FILE_NAME) is DatabaseHealth.DAMAGED


def test_a_log_left_by_a_crashed_client_is_not_damage(tmp_path: Path) -> None:
    """The client uses a write-ahead log. Killed before it could fold the log
    into the database, it leaves both, without the shared-memory file."""
    source = tmp_path / "running"
    path = create_client_database(source)
    writer = sqlite3.connect(path)
    writer.execute("PRAGMA journal_mode = WAL")
    writer.execute("PRAGMA wal_autocheckpoint = 0")
    writer.execute(
        "INSERT INTO item (driveId, id, name, type, mtime) VALUES "
        "('d1', 'f1', 'a.txt', 'file', '2026-11-25T10:00:00Z')"
    )
    writer.commit()
    crashed = tmp_path / "crashed"
    crashed.mkdir()
    shutil.copy(path, crashed / DATABASE_FILE_NAME)
    shutil.copy(f"{path}-wal", crashed / f"{DATABASE_FILE_NAME}-wal")
    writer.close()
    copied = crashed / DATABASE_FILE_NAME
    log = Path(f"{copied}-wal")
    before = (copied.read_bytes(), log.read_bytes())

    assert check_database(copied) is DatabaseHealth.USABLE
    # Nothing written: the log is still there for the client to apply.
    assert (copied.read_bytes(), log.read_bytes()) == before


def test_a_database_that_cannot_be_read_is_left_to_the_client(
    unwritable: Path,
) -> None:
    path = create_client_database(unwritable)
    path.chmod(0)
    try:
        assert check_database(path) is DatabaseHealth.UNCHECKED
    finally:
        path.chmod(0o600)


def test_a_database_in_use_is_left_to_the_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(database_module, "_BUSY_TIMEOUT", 0.05)
    path = create_client_database(tmp_path)
    other = sqlite3.connect(path)
    other.execute("BEGIN EXCLUSIVE")
    try:
        assert check_database(path) is DatabaseHealth.UNCHECKED
    finally:
        other.close()


# --- setting a damaged one aside --------------------------------------------------


def test_set_aside_with_its_log_and_never_deleted(tmp_path: Path) -> None:
    path = tmp_path / DATABASE_FILE_NAME
    for suffix, text in (("", "db"), ("-wal", "wal"), ("-shm", "shm")):
        Path(f"{path}{suffix}").write_text(text)

    moved = set_aside(path)

    assert moved == tmp_path / f"{DATABASE_FILE_NAME}.damaged"
    assert moved.read_text() == "db"
    assert Path(f"{moved}-wal").read_text() == "wal"
    assert Path(f"{moved}-shm").read_text() == "shm"
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        f"{DATABASE_FILE_NAME}.damaged",
        f"{DATABASE_FILE_NAME}.damaged-shm",
        f"{DATABASE_FILE_NAME}.damaged-wal",
    ]


def test_only_the_latest_copy_is_kept(tmp_path: Path) -> None:
    path = tmp_path / DATABASE_FILE_NAME
    path.write_text("first")
    Path(f"{path}-wal").write_text("first log")
    set_aside(path)
    path.write_text("second")

    moved = set_aside(path)

    assert moved.read_text() == "second"
    # The first copy's log would be applied to the second one.
    assert not Path(f"{moved}-wal").exists()


# --- the client's own words -------------------------------------------------------


@pytest.mark.parametrize(
    "line",
    [CORRUPT, NOT_A_DATABASE, SCHEMA_MISMATCH, MALFORMED, NOT_A_DATABASE_LATER],
)
def test_the_client_saying_its_database_is_damaged(line: str) -> None:
    assert is_database_damaged(line)


@pytest.mark.parametrize(
    "line",
    [
        DISK_FULL,
        "Opening the item database ...",
        "Performing a database consistency and integrity check on locally stored data",
        "The database file could not be opened. Please check that the database "
        "file exists, has the correct permissions",
    ],
)
def test_other_database_messages_are_not_damage(line: str) -> None:
    assert not is_database_damaged(line)


# --- before a run -----------------------------------------------------------------


@pytest.mark.parametrize("command", ["start_sync", "sync_now"])
def test_a_lost_record_of_a_two_way_account_is_confirmed_again(
    harness: Harness, command: str
) -> None:
    database_of(harness).unlink()

    getattr(harness.provider, command)(harness.account)

    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.error_message == RECORD_LOST
    assert status.reconciliation_required
    assert harness.runner.runs == []
    assert harness.scheduler.pending == []  # waits for the user
    assert not two_way_ready(harness)
    # Asked again later, as an unconfirmed first run.
    harness.provider.sync_now(harness.account)
    assert harness.status().error_message == FIRST_TWO_WAY_REQUIRED


def test_the_confirmed_merge_then_runs_and_counts(harness: Harness) -> None:
    database_of(harness).unlink()
    harness.provider.start_sync(harness.account)

    harness.provider.reconcile(harness.account)
    assert "--sync" in harness.runner.last.spec.arguments
    create_client_database(database_of(harness).parent)  # as the client does
    harness.runner.last.finish(OK)

    assert two_way_ready(harness)
    harness.provider.start_sync(harness.account)
    assert "--monitor" in harness.runner.last.spec.arguments


def test_a_damaged_record_of_a_two_way_account_is_set_aside_and_confirmed(
    harness: Harness,
) -> None:
    path = database_of(harness)
    damage(path)
    damaged_bytes = path.read_bytes()

    harness.provider.start_sync(harness.account)

    status = harness.status()
    assert status.error_message == RECORD_DAMAGED_TWO_WAY.format(
        name=DATABASE_FILE_NAME
    )
    assert status.reconciliation_required
    assert harness.runner.runs == []
    assert not path.exists()
    assert path.with_name(f"{DATABASE_FILE_NAME}.damaged").read_bytes() == (
        damaged_bytes
    )
    assert not two_way_ready(harness)


def test_a_damaged_record_of_a_one_way_account_is_rebuilt_by_the_run(
    harness: Harness,
) -> None:
    one_way(harness)
    damage(database_of(harness))

    harness.provider.sync_now(harness.account)

    assert harness.state() is SyncState.STARTING
    assert harness.status().warning_message == RECORD_REBUILT.format(
        name=DATABASE_FILE_NAME
    )
    assert not database_of(harness).exists()  # the client starts a new one


def test_a_one_way_account_without_a_record_simply_runs(harness: Harness) -> None:
    one_way(harness)
    database_of(harness).unlink()
    harness.provider.sync_now(harness.account)
    assert harness.state() is SyncState.STARTING
    assert harness.status().warning_message is None


def test_a_usable_record_changes_nothing(harness: Harness) -> None:
    harness.provider.start_sync(harness.account)
    assert harness.state() is SyncState.STARTING
    assert harness.status().warning_message is None
    assert two_way_ready(harness)


def test_an_unreadable_record_is_left_to_the_client(
    harness: Harness, unwritable: Path
) -> None:
    path = database_of(harness)
    path.chmod(0)
    try:
        harness.provider.start_sync(harness.account)
    finally:
        path.chmod(0o600)
    assert harness.state() is SyncState.STARTING
    assert path.exists()


def test_a_record_that_cannot_be_set_aside_blocks_the_run(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    damage(database_of(harness))

    def refuse(path: Path) -> Path:
        raise PermissionError(13, "Permission denied", str(path))

    # Writing the configuration makes the directory writable again, so the
    # rename is refused here rather than through permissions.
    monkeypatch.setattr(provider_module, "set_aside", refuse)
    harness.provider.start_sync(harness.account)

    status = harness.status()
    assert status.state is SyncState.ERROR
    assert "could not be set aside" in (status.error_message or "")
    assert harness.runner.runs == []
    assert harness.scheduler.pending == []
    assert database_of(harness).exists()


def test_the_lock_is_released_after_a_refusal(harness: Harness) -> None:
    database_of(harness).unlink()
    harness.provider.start_sync(harness.account)
    create_client_database(database_of(harness).parent)
    harness.provider.reconcile(harness.account)
    assert harness.state() is SyncState.STARTING


# --- the preview ------------------------------------------------------------------


def test_the_preview_of_a_lost_record_previews_the_merge(harness: Harness) -> None:
    database_of(harness).unlink()
    results: list[SyncPreview | PreviewFailure] = []

    harness.provider.preview(harness.account, results.append)

    assert "--dry-run" in harness.runner.last.spec.arguments
    assert not two_way_ready(harness)  # what follows must be confirmed


def test_the_preview_sets_a_damaged_record_aside(harness: Harness) -> None:
    damage(database_of(harness))
    harness.provider.preview(harness.account, lambda _: None)
    assert "--dry-run" in harness.runner.last.spec.arguments
    assert database_of(harness).with_name(f"{DATABASE_FILE_NAME}.damaged").exists()


# --- during a run -----------------------------------------------------------------


@pytest.mark.parametrize(
    "lines",
    [[CORRUPT], [NOT_A_DATABASE], [MALFORMED], [SCHEMA_MISMATCH, SCHEMA_RESYNC]],
    ids=["corrupt", "not a database", "malformed", "schema"],
)
def test_damage_found_by_the_client_is_set_aside_and_confirmed(
    harness: Harness, lines: list[str]
) -> None:
    harness.provider.start_sync(harness.account)
    for line in lines:
        harness.runner.last.emit(line)
    harness.runner.last.finish(FAILED)

    status = harness.status()
    assert status.error_message == RECORD_DAMAGED_TWO_WAY.format(
        name=DATABASE_FILE_NAME
    )
    assert status.error_message != RESYNC_REQUIRED
    assert status.reconciliation_required
    assert harness.scheduler.pending == []  # not started again by itself
    assert not database_of(harness).exists()
    assert database_of(harness).with_name(f"{DATABASE_FILE_NAME}.damaged").exists()
    assert not two_way_ready(harness)


@pytest.mark.parametrize(
    "lines", [[CORRUPT], [SCHEMA_MISMATCH, SCHEMA_RESYNC]], ids=["corrupt", "schema"]
)
def test_damage_found_by_a_one_way_client_is_rebuilt_by_the_next_run(
    harness: Harness, lines: list[str]
) -> None:
    """Even when the client also asks for --resync, which cannot help."""
    one_way(harness)
    harness.provider.start_sync(harness.account)
    for line in lines:
        harness.runner.last.emit(line, OutputStream.STDERR)
    harness.runner.last.finish(FAILED)

    status = harness.status()
    assert not status.reconciliation_required
    assert "rebuilt by the next run" in (status.error_message or "")
    assert status.restart_pending  # the continuous client is started again
    harness.scheduler.run_all()
    assert len(harness.runner.runs) == 2


def test_damage_during_the_confirmed_merge_is_confirmed_again(
    tmp_path: Path,
) -> None:
    harness = Harness(tmp_path)
    harness.sign_in(first_two_way_done=False)
    harness.provider.reconcile(harness.account)
    create_client_database(database_of(harness).parent)
    harness.runner.last.emit(MALFORMED)
    harness.runner.last.finish(FAILED)

    assert harness.status().reconciliation_required
    assert not two_way_ready(harness)


def test_an_expired_sign_in_comes_first(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(CORRUPT)
    harness.runner.last.emit("couldn't refresh the token: invalid_grant")
    harness.runner.last.finish(FAILED)

    status = harness.status()
    assert status.error_message == SIGN_IN_EXPIRED
    assert status.sign_in_required
    assert not status.reconciliation_required
    # The damaged database is out of the way all the same.
    assert not database_of(harness).exists()


def test_damage_that_cannot_be_set_aside_is_not_retried(
    harness: Harness, unwritable: Path
) -> None:
    harness.provider.start_sync(harness.account)
    harness.runner.last.emit(CORRUPT)
    database_of(harness).parent.chmod(0o500)
    harness.runner.last.finish(FAILED)

    status = harness.status()
    assert "could not be set aside" in (status.error_message or "")
    assert harness.scheduler.pending == []
    assert database_of(harness).exists()


def test_a_full_disk_is_not_damage(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(DISK_FULL)
    harness.runner.last.finish(FAILED)
    assert database_of(harness).exists()
    assert two_way_ready(harness)
    assert not harness.status().reconciliation_required


def test_the_schema_request_alone_is_still_a_resync_request() -> None:
    # Kept: the client's other --resync requests are told apart from damage.
    assert is_resync_request(SCHEMA_RESYNC)
    assert not is_database_damaged(SCHEMA_RESYNC)
