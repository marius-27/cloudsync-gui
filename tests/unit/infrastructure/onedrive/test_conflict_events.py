"""Versions the OneDrive client v2.5.12 sets aside (``safeBackup``, stage 15).

The message is the client's (src/util.d), printed at ``--verbose``, which
both one-off runs and the monitor use.
"""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import SyncConflict
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    SafeBackup,
    safe_backup,
)
from tests.unit.infrastructure.onedrive.test_provider import START, Harness

MESSAGE = (
    "The local item is out-of-sync with OneDrive, {action} to preserve existing "
    "file and prevent local data loss: {path} -> {backup}"
)


def line(path: str, backup: str, action: str = "preserving") -> str:
    return MESSAGE.format(action=action, path=path, backup=backup)


@pytest.mark.parametrize(
    ("path", "backup"),
    [
        ("./Docs/plan.txt", "./Docs/plan-laptop-safeBackup-0001.txt"),
        ("notes", "notes-my-pc-safeBackup-0012"),  # no extension
        ("a -> b.txt", "a -> b-laptop-safeBackup-0001.txt"),
        ("./.bashrc", "./.bashrc-laptop-safeBackup-0001"),
        ("x.tar.gz", "x.tar-host-safeBackup-0002.gz"),  # D's extension(): last dot
    ],
)
def test_the_backup_of_a_replaced_file(path: str, backup: str) -> None:
    assert safe_backup(line(path, backup)) == SafeBackup(path, backup, True)


def test_a_file_deleted_online_is_renamed() -> None:
    text = line("old.txt", "old-laptop-safeBackup-0001.txt", action="renaming")
    assert safe_backup(text) == SafeBackup(
        "old.txt", "old-laptop-safeBackup-0001.txt", False
    )


@pytest.mark.parametrize(
    "text",
    [
        line("a.txt", "b-laptop-safeBackup-0001.txt"),  # not a's backup
        line("a.txt", "a-laptop-safeBackup-1.txt"),  # the counter has 4 digits
        line("a.txt", "a.txt.bak"),
        "Uploading new file: a.txt",
        "DRY-RUN: Skipping renaming local file to preserve existing file and "
        "prevent data loss: a.txt -> a-laptop-safeBackup-0001.txt",
    ],
)
def test_other_lines_are_no_backup(text: str) -> None:
    assert safe_backup(text) is None


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def reported(harness: Harness, *lines: str) -> list[tuple[SyncConflict, ...]]:
    found: list[tuple[SyncConflict, ...]] = []
    harness.provider._on_conflicts = found.append
    harness.sign_in()
    harness.provider.start_sync(harness.account)
    for text in lines:
        harness.runner.last.emit(text)
    return found


def test_reported_as_soon_as_the_client_says_so(harness: Harness) -> None:
    found = reported(
        harness,
        line("./Docs/plan.txt", "./Docs/plan-laptop-safeBackup-0001.txt"),
        line("gone.txt", "gone-laptop-safeBackup-0001.txt", action="renaming"),
    )
    assert len(found) == 2
    (replaced,), (deleted,) = found
    assert replaced == SyncConflict(
        account_id=harness.account.id,
        path=PurePosixPath("Docs/plan.txt"),
        detected_at=replaced.detected_at,
        local_copy=PurePosixPath("Docs/plan-laptop-safeBackup-0001.txt"),
        online_copy=PurePosixPath("Docs/plan.txt"),
    )
    assert replaced.detected_at >= START
    assert deleted.online_copy is None
    assert deleted.local_copy == PurePosixPath("gone-laptop-safeBackup-0001.txt")


def test_paths_outside_the_folder_are_not_reported(harness: Harness) -> None:
    found = reported(
        harness,
        line("/etc/passwd", "/etc/passwd-x-safeBackup-0001"),
        line("../up.txt", "../up-x-safeBackup-0001.txt"),
    )
    assert found == []
