"""Listing the files kept aside in the backups folder (D37)."""

import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import AccountId, KeptBackup
from cloudsync_gui.infrastructure.kept_backups import (
    TrashError,
    current_file,
    find_safe_backups,
    list_kept_backups,
    restore_kept_backup,
    run_time,
    trash_kept_backups,
)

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


NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
NOW_FOLDER = NOW.astimezone().strftime("%Y-%m-%d_%H-%M-%S")


@pytest.fixture
def backups(tmp_path: Path) -> Path:
    return tmp_path / "backups"


@pytest.fixture
def local(tmp_path: Path) -> Path:
    folder = tmp_path / "Drive"
    folder.mkdir()
    return folder


def only_backup(backups: Path) -> KeptBackup:
    (entry,) = list_kept_backups(backups, WORK)
    return entry


def restore(entry: KeptBackup, local: Path, backups: Path) -> KeptBackup | None:
    return restore_kept_backup(entry, local, backups, clock=lambda: NOW)


def test_restore_to_a_free_place(backups: Path, local: Path) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "docs" / "plan.txt", "old")

    replaced = restore(only_backup(backups), local, backups)

    assert replaced is None
    assert (local / "docs" / "plan.txt").read_text(encoding="utf-8") == "old"
    assert list_kept_backups(backups, WORK) == []
    assert not (backups / "work" / "2026-12-02_09-00-00").exists()
    assert (backups / "work").is_dir()


def test_restore_keeps_the_current_file_as_a_new_backup(
    backups: Path, local: Path
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "docs" / "plan.txt", "old")
    write(backups / "work" / "2026-12-02_09-00-00" / "other.txt", "stays")
    write(local / "docs" / "plan.txt", "current")

    replaced = restore(only_backup_named(backups, "docs/plan.txt"), local, backups)

    assert (local / "docs" / "plan.txt").read_text(encoding="utf-8") == "old"
    assert replaced is not None
    assert replaced.run_folder == backups / "work" / NOW_FOLDER
    assert replaced.path == PurePosixPath("docs/plan.txt")
    assert replaced.size == len("current")
    assert replaced.taken_at == NOW.astimezone()
    assert replaced.file.read_text(encoding="utf-8") == "current"
    assert [
        (e.run_folder.name, str(e.path)) for e in list_kept_backups(backups, WORK)
    ] == [
        (NOW_FOLDER, "docs/plan.txt"),
        ("2026-12-02_09-00-00", "other.txt"),
    ]


def only_backup_named(backups: Path, path: str) -> KeptBackup:
    (entry,) = [e for e in list_kept_backups(backups, WORK) if str(e.path) == path]
    return entry


def test_restoring_twice_in_the_same_second_uses_two_folders(
    backups: Path, local: Path
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "a.txt", "old a")
    write(backups / "work" / "2026-12-02_09-00-00" / "b.txt", "old b")
    write(local / "a.txt", "new a")
    write(local / "b.txt", "new b")

    first = restore(only_backup_named(backups, "a.txt"), local, backups)
    second = restore(only_backup_named(backups, "b.txt"), local, backups)

    assert first is not None and second is not None
    assert first.run_folder.name == NOW_FOLDER
    assert second.run_folder.name == f"{NOW_FOLDER}_2"


def test_a_failed_move_puts_the_current_file_back(
    backups: Path, local: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "plan.txt", "old")
    write(local / "plan.txt", "current")
    entry = only_backup(backups)
    real_rename = os.rename

    def rename(source: os.PathLike[str] | str, target: os.PathLike[str] | str) -> None:
        if Path(source) == entry.file:
            raise PermissionError(13, "Permission denied")
        real_rename(source, target)

    monkeypatch.setattr(os, "rename", rename)
    with pytest.raises(PermissionError):
        restore(entry, local, backups)

    assert (local / "plan.txt").read_text(encoding="utf-8") == "current"
    assert entry.file.read_text(encoding="utf-8") == "old"


def test_something_else_at_the_place_stops_the_restore(
    backups: Path, local: Path, tmp_path: Path
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "plan.txt", "old")
    (local / "plan.txt").mkdir()
    entry = only_backup(backups)
    with pytest.raises(OSError, match="not a regular file"):
        restore(entry, local, backups)
    (local / "plan.txt").rmdir()
    (local / "plan.txt").symlink_to(write(tmp_path / "elsewhere.txt"))
    with pytest.raises(OSError, match="not a regular file"):
        restore(entry, local, backups)
    assert entry.file.read_text(encoding="utf-8") == "old"
    assert (tmp_path / "elsewhere.txt").read_text(encoding="utf-8") == "x"


def test_a_place_reached_through_a_link_is_refused(
    backups: Path, local: Path, tmp_path: Path
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "docs" / "plan.txt", "old")
    (tmp_path / "outside").mkdir()
    (local / "docs").symlink_to(tmp_path / "outside")
    with pytest.raises(OSError, match="not a folder"):
        restore(only_backup(backups), local, backups)
    assert list((tmp_path / "outside").iterdir()) == []


def test_a_missing_local_folder_is_refused(backups: Path, tmp_path: Path) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "plan.txt", "old")
    with pytest.raises(OSError, match="does not exist"):
        restore(only_backup(backups), tmp_path / "gone", backups)


def test_a_backup_that_is_gone_is_refused(backups: Path, local: Path) -> None:
    entry = only_backup_after_write(backups)
    entry.file.unlink()
    with pytest.raises(OSError, match="no longer there"):
        restore(entry, local, backups)


def only_backup_after_write(backups: Path) -> KeptBackup:
    write(backups / "work" / "2026-12-02_09-00-00" / "plan.txt", "old")
    return only_backup(backups)


@pytest.mark.parametrize(
    "change",
    [
        {"path": PurePosixPath("../plan.txt")},
        {"path": PurePosixPath("/etc/passwd")},
        {"path": PurePosixPath(".")},
        {"account_id": AccountId("other")},
        {"account_id": AccountId("../work")},
    ],
)
def test_a_backup_from_elsewhere_is_refused(
    backups: Path, local: Path, change: dict[str, object]
) -> None:
    entry = replace(only_backup_after_write(backups), **change)  # type: ignore[arg-type]
    with pytest.raises(OSError):
        restore(entry, local, backups)
    assert list(local.iterdir()) == []


def test_a_run_folder_outside_the_backups_is_refused(
    backups: Path, local: Path, tmp_path: Path
) -> None:
    write(tmp_path / "elsewhere" / "plan.txt", "theirs")
    entry = replace(only_backup_after_write(backups), run_folder=tmp_path / "elsewhere")
    with pytest.raises(OSError, match="not one of the account's backups"):
        restore(entry, local, backups)
    assert (tmp_path / "elsewhere" / "plan.txt").exists()


def test_a_linked_run_folder_is_refused(
    backups: Path, local: Path, tmp_path: Path
) -> None:
    write(tmp_path / "elsewhere" / "plan.txt", "theirs")
    (backups / "work").mkdir(parents=True)
    (backups / "work" / "2026-12-02_09-00-00").symlink_to(tmp_path / "elsewhere")
    entry = KeptBackup(
        account_id=WORK,
        run_folder=backups / "work" / "2026-12-02_09-00-00",
        path=PurePosixPath("plan.txt"),
        taken_at=None,
        size=6,
        modified_at=NOW,
    )
    with pytest.raises(OSError, match="is a link"):
        restore(entry, local, backups)
    assert (tmp_path / "elsewhere" / "plan.txt").exists()
    assert list(local.iterdir()) == []


class FakeTrash:
    """Moves files into a folder standing in for the desktop's trash."""

    def __init__(self, folder: Path, *, refuse: str | None = None) -> None:
        self.folder = folder
        self.refuse = refuse
        folder.mkdir(parents=True, exist_ok=True)

    def __call__(self, file: Path) -> bool:
        if file.name == self.refuse:
            return False
        file.rename(self.folder / file.name)
        return True


def test_trash_moves_the_files_and_removes_empty_folders(
    backups: Path, tmp_path: Path
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "docs" / "plan.txt", "old")
    write(backups / "work" / "2026-12-02_09-00-00" / "keep.txt", "stays")
    write(backups / "work" / "2026-12-01_09-00-00" / "notes.md", "old")
    chosen = [e for e in list_kept_backups(backups, WORK) if e.path.name != "keep.txt"]
    trash = FakeTrash(tmp_path / "Trash")

    assert trash_kept_backups(chosen, backups, trash=trash) == 2

    assert sorted(p.name for p in trash.folder.iterdir()) == ["notes.md", "plan.txt"]
    assert [str(e.path) for e in list_kept_backups(backups, WORK)] == ["keep.txt"]
    assert not (backups / "work" / "2026-12-02_09-00-00" / "docs").exists()
    assert not (backups / "work" / "2026-12-01_09-00-00").exists()
    assert (backups / "work").is_dir()


def test_without_a_trash_nothing_more_is_removed(backups: Path, tmp_path: Path) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "a.txt")
    write(backups / "work" / "2026-12-02_09-00-00" / "b.txt")
    write(backups / "work" / "2026-12-02_09-00-00" / "c.txt")
    trash = FakeTrash(tmp_path / "Trash", refuse="b.txt")

    with pytest.raises(TrashError, match="could not be moved to the trash") as caught:
        trash_kept_backups(list_kept_backups(backups, WORK), backups, trash=trash)

    assert caught.value.moved == 1
    assert [str(e.path) for e in list_kept_backups(backups, WORK)] == [
        "b.txt",
        "c.txt",
    ]


def test_one_backup_from_elsewhere_stops_all_before_any_move(
    backups: Path, tmp_path: Path
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "a.txt")
    write(tmp_path / "elsewhere" / "b.txt")
    good = only_backup(backups)
    bad = replace(good, run_folder=tmp_path / "elsewhere", path=PurePosixPath("b.txt"))
    trash = FakeTrash(tmp_path / "Trash")

    with pytest.raises(OSError, match="not one of the account's backups"):
        trash_kept_backups([good, bad], backups, trash=trash)

    assert list(trash.folder.iterdir()) == []
    assert good.file.exists()
    assert (tmp_path / "elsewhere" / "b.txt").exists()


def test_find_the_onedrive_clients_own_copies(local: Path, tmp_path: Path) -> None:
    write(local / "plan-laptop-safeBackup-0001.txt", "mine")
    write(local / "docs" / "archive.tar-my-pc-safeBackup-0012.gz")
    write(local / "docs" / "Makefile-laptop-safeBackup-0002")
    write(local / "plan.txt")
    write(local / "safeBackup-0001.txt")
    write(local / "plan-safeBackup-0001.txt")
    write(local / "plan-laptop-safeBackup-001.txt")
    write(local / "plan-laptop-safeBackup-0001.txt.part")
    write(tmp_path / "outside" / "x-laptop-safeBackup-0001.txt")
    (local / "linked").symlink_to(tmp_path / "outside")
    (local / "y-laptop-safeBackup-0001.txt").symlink_to(
        tmp_path / "outside" / "x-laptop-safeBackup-0001.txt"
    )

    found = find_safe_backups(local, WORK)

    assert [str(entry.path) for entry in found] == [
        "docs/Makefile-laptop-safeBackup-0002",
        "docs/archive.tar-my-pc-safeBackup-0012.gz",
        "plan-laptop-safeBackup-0001.txt",
    ]
    entry = found[2]
    assert entry.beside_original
    assert entry.run_folder == local
    assert entry.file == local / "plan-laptop-safeBackup-0001.txt"
    assert entry.taken_at is None
    assert entry.size == len("mine")


def test_an_unreadable_subfolder_is_skipped(local: Path) -> None:
    write(local / "a-laptop-safeBackup-0001.txt")
    write(local / "closed" / "b-laptop-safeBackup-0001.txt")
    (local / "closed").chmod(0)
    try:
        found = find_safe_backups(local, WORK)
    finally:
        (local / "closed").chmod(0o700)
    assert [str(entry.path) for entry in found] == ["a-laptop-safeBackup-0001.txt"]


def test_no_local_folder_no_copies(tmp_path: Path) -> None:
    assert find_safe_backups(tmp_path / "gone", WORK) == []
    write(tmp_path / "real" / "a-laptop-safeBackup-0001.txt")
    (tmp_path / "link").symlink_to(tmp_path / "real")
    assert find_safe_backups(tmp_path / "link", WORK) == []


def test_onedrive_copies_are_never_restored_or_trashed(
    local: Path, backups: Path, tmp_path: Path
) -> None:
    write(local / "plan-laptop-safeBackup-0001.txt", "mine")
    (entry,) = find_safe_backups(local, WORK)
    with pytest.raises(OSError, match="not one of the account's backups"):
        restore(entry, local, backups)
    with pytest.raises(OSError, match="not one of the account's backups"):
        trash_kept_backups([entry], backups, trash=FakeTrash(tmp_path / "Trash"))
    assert entry.file.read_text(encoding="utf-8") == "mine"


def test_the_current_file_of_a_kept_backup(backups: Path, local: Path) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "docs" / "plan.txt", "old")
    entry = only_backup(backups)
    assert current_file(entry, local) is None
    write(local / "docs" / "plan.txt", "new")
    assert current_file(entry, local) == local / "docs" / "plan.txt"


def test_the_file_a_onedrive_copy_was_made_from(local: Path) -> None:
    write(local / "my-plan-laptop-safeBackup-0001.txt", "mine")
    write(local / "Makefile-my-pc-safeBackup-0002", "mine")
    copies = {str(e.path): e for e in find_safe_backups(local, WORK)}
    copy = copies["my-plan-laptop-safeBackup-0001.txt"]
    assert current_file(copy, local) is None
    write(local / "my.txt", "shorter name")
    assert current_file(copy, local) == local / "my.txt"
    write(local / "my-plan.txt", "longest name wins")
    assert current_file(copy, local) == local / "my-plan.txt"
    write(local / "Makefile-my", "")
    assert current_file(copies["Makefile-my-pc-safeBackup-0002"], local) == (
        local / "Makefile-my"
    )


def test_a_current_file_through_a_link_does_not_count(
    backups: Path, local: Path, tmp_path: Path
) -> None:
    write(backups / "work" / "2026-12-02_09-00-00" / "docs" / "plan.txt", "old")
    write(tmp_path / "outside" / "plan.txt", "theirs")
    (local / "docs").symlink_to(tmp_path / "outside")
    assert current_file(only_backup(backups), local) is None
    (local / "docs").unlink()
    (local / "docs").mkdir()
    (local / "docs" / "plan.txt").symlink_to(tmp_path / "outside" / "plan.txt")
    assert current_file(only_backup(backups), local) is None


def test_a_place_outside_the_folder_has_no_current_file(
    backups: Path, local: Path
) -> None:
    entry = replace(only_backup_after_write(backups), path=PurePosixPath("../x"))
    assert current_file(entry, local) is None
