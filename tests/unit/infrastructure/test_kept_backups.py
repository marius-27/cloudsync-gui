"""Listing the files kept aside in the backups folder (D37)."""

import os
from datetime import datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.infrastructure.kept_backups import list_kept_backups, run_time

WORK = AccountId("work")


def write(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_run_time_reads_the_folder_name_in_local_time() -> None:
    expected = datetime(2026, 12, 25, 17, 29, 58).astimezone()
    assert run_time("2026-12-25_17-29-58") == expected
    assert run_time("2026-12-25_17-29-58_2") == expected
    assert run_time("2026-12-25_17-29-58_12") == expected


@pytest.mark.parametrize(
    "name",
    [
        "",
        "notes",
        "2026-13-25_17-29-58",
        "2026-12-25_17-29-58x",
        "2026-12-25_17-29-58_",
        "2026-12-25_17-29-58_x",
    ],
)
def test_run_time_of_other_names_is_none(name: str) -> None:
    assert run_time(name) is None


def test_newest_run_first_and_files_in_folder_order(tmp_path: Path) -> None:
    account = tmp_path / "work"
    write(account / "2026-12-01_09-00-00" / "old.txt")
    write(account / "2026-12-02_09-00-00" / "b.txt", "four")
    write(account / "2026-12-02_09-00-00" / "a" / "z.txt")
    write(account / "2026-12-02_09-00-00_2" / "later.txt")
    write(account / "2026-12-02_09-00-00_10" / "latest.txt")

    found = list_kept_backups(tmp_path, WORK)

    assert [(entry.run_folder.name, str(entry.path)) for entry in found] == [
        ("2026-12-02_09-00-00_10", "latest.txt"),
        ("2026-12-02_09-00-00_2", "later.txt"),
        ("2026-12-02_09-00-00", "a/z.txt"),
        ("2026-12-02_09-00-00", "b.txt"),
        ("2026-12-01_09-00-00", "old.txt"),
    ]
    entry = found[3]
    assert entry.account_id == WORK
    assert entry.path == PurePosixPath("b.txt")
    assert entry.size == 4
    assert entry.file == account / "2026-12-02_09-00-00" / "b.txt"
    assert entry.taken_at == datetime(2026, 12, 2, 9, 0).astimezone()
    assert entry.modified_at.tzinfo is not None


def test_a_folder_not_named_by_the_application_has_no_run_time(
    tmp_path: Path,
) -> None:
    write(tmp_path / "work" / "copied by hand" / "note.txt")
    (entry,) = list_kept_backups(tmp_path, WORK)
    assert entry.taken_at is None
    assert entry.path == PurePosixPath("note.txt")


def test_only_the_accounts_own_regular_files(tmp_path: Path) -> None:
    run = tmp_path / "work" / "2026-12-02_09-00-00"
    write(run / "kept.txt")
    write(tmp_path / "home" / "elsewhere" / "secret.txt")
    write(tmp_path / "other" / "2026-12-02_09-00-00" / "theirs.txt")
    (run / "file link").symlink_to(tmp_path / "home" / "elsewhere" / "secret.txt")
    (run / "folder link").symlink_to(tmp_path / "home" / "elsewhere")
    (tmp_path / "work" / "run link").symlink_to(tmp_path / "home")
    write(tmp_path / "work" / "loose.txt")
    os.mkfifo(run / "pipe")

    found = list_kept_backups(tmp_path, WORK)

    assert [str(entry.path) for entry in found] == ["kept.txt"]


def test_no_backups(tmp_path: Path) -> None:
    assert list_kept_backups(tmp_path, WORK) == []
    assert list_kept_backups(tmp_path / "missing", WORK) == []
    (tmp_path / "work").mkdir()
    assert list_kept_backups(tmp_path, WORK) == []


def test_an_account_folder_reached_through_a_link_is_not_listed(
    tmp_path: Path,
) -> None:
    write(tmp_path / "real" / "2026-12-02_09-00-00" / "kept.txt")
    (tmp_path / "work").symlink_to(tmp_path / "real")
    assert list_kept_backups(tmp_path, WORK) == []


@pytest.mark.parametrize("account_id", ["../work", "work/..", ".", ""])
def test_an_unsafe_account_id_lists_nothing(tmp_path: Path, account_id: str) -> None:
    write(tmp_path / "work" / "2026-12-02_09-00-00" / "kept.txt")
    assert list_kept_backups(tmp_path / "work", AccountId(account_id)) == []
