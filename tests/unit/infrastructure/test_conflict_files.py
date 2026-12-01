"""Keeping both versions under clear names, in the local folder (D32)."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import CloudAccount, ConflictChoice, SyncConflict
from cloudsync_gui.infrastructure.conflict_files import (
    LocalConflictResolver,
    clear_name,
)

FOUND = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
DAY = FOUND.astimezone().strftime("%Y-%m-%d")
BOTH = ConflictChoice.KEEP_BOTH


@pytest.fixture
def account(google_account: CloudAccount, tmp_path: Path) -> CloudAccount:
    return replace(
        google_account,
        sync_target=replace(google_account.sync_target, local_path=tmp_path),
    )


def files(root: Path, **contents: str) -> None:
    for name, text in contents.items():
        path = root / name.replace("__", "/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def listing(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): path.read_text()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def conflict(path: str, local: str | None, online: str | None) -> SyncConflict:
    return SyncConflict(
        account_id="work",  # type: ignore[arg-type]
        path=PurePosixPath(path),
        detected_at=FOUND,
        local_copy=None if local is None else PurePosixPath(local),
        online_copy=None if online is None else PurePosixPath(online),
    )


def keep_both(account: CloudAccount, found: SyncConflict) -> dict[str, str]:
    LocalConflictResolver().resolve(account, found, BOTH)
    return listing(account.sync_target.local_path)


def test_bisync_without_a_winner(account: CloudAccount, tmp_path: Path) -> None:
    files(
        tmp_path,
        **{"Docs__plan.txt.conflict1": "mine", "Docs__plan.txt.conflict2": "theirs"},
    )
    found = conflict(
        "Docs/plan.txt", "Docs/plan.txt.conflict1", "Docs/plan.txt.conflict2"
    )
    assert keep_both(account, found) == {
        "Docs/plan.txt": "theirs",
        f"Docs/plan (local {DAY}).txt": "mine",
    }


def test_bisync_with_the_online_version_winning(
    account: CloudAccount, tmp_path: Path
) -> None:
    files(tmp_path, **{"plan.txt": "theirs", "plan.txt.conflict1": "mine"})
    found = conflict("plan.txt", "plan.txt.conflict1", "plan.txt")
    assert keep_both(account, found) == {
        "plan.txt": "theirs",
        f"plan (local {DAY}).txt": "mine",
    }


def test_bisync_with_this_computers_version_winning(
    account: CloudAccount, tmp_path: Path
) -> None:
    files(tmp_path, **{"plan.txt": "mine", "plan.txt.conflict1": "theirs"})
    found = conflict("plan.txt", "plan.txt", "plan.txt.conflict1")
    assert keep_both(account, found) == {
        "plan.txt": "mine",
        f"plan (online {DAY}).txt": "theirs",
    }


def test_onedrive_replacement(account: CloudAccount, tmp_path: Path) -> None:
    files(tmp_path, **{"plan.txt": "theirs", "plan-pc-safeBackup-0001.txt": "mine"})
    found = conflict("plan.txt", "plan-pc-safeBackup-0001.txt", "plan.txt")
    assert keep_both(account, found) == {
        "plan.txt": "theirs",
        f"plan (local {DAY}).txt": "mine",
    }


def test_onedrive_deleted_online(account: CloudAccount, tmp_path: Path) -> None:
    files(tmp_path, **{"old-pc-safeBackup-0001.txt": "mine"})
    found = conflict("old.txt", "old-pc-safeBackup-0001.txt", None)
    assert keep_both(account, found) == {f"old (local {DAY}).txt": "mine"}


def test_clear_names_never_take_a_used_one(tmp_path: Path) -> None:
    files(
        tmp_path, **{f"plan (local {DAY}).txt": "x", f"plan (local {DAY} 2).txt": "y"}
    )
    assert clear_name(PurePosixPath("plan.txt"), "local", FOUND, tmp_path) == (
        PurePosixPath(f"plan (local {DAY} 3).txt")
    )
    assert clear_name(PurePosixPath("a/.bashrc"), "local", FOUND, tmp_path) == (
        PurePosixPath(f"a/.bashrc (local {DAY})")
    )


def test_a_taken_name_undoes_everything(account: CloudAccount, tmp_path: Path) -> None:
    # The user made a new plan.txt since: nothing may be overwritten.
    files(
        tmp_path,
        **{
            "plan.txt": "new",
            "plan.txt.conflict1": "mine",
            "plan.txt.conflict2": "theirs",
        },
    )
    found = conflict("plan.txt", "plan.txt.conflict1", "plan.txt.conflict2")
    before = listing(tmp_path)
    with pytest.raises(FileExistsError):
        LocalConflictResolver().resolve(account, found, BOTH)
    assert listing(tmp_path) == before


def test_a_later_failure_undoes_the_first_rename(
    account: CloudAccount, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files(tmp_path, **{"plan.txt.conflict1": "mine", "plan.txt.conflict2": "theirs"})
    found = conflict("plan.txt", "plan.txt.conflict1", "plan.txt.conflict2")
    before = listing(tmp_path)
    real_rename = __import__("os").rename
    calls: list[str] = []

    def rename_once(old: str, new: str) -> None:
        calls.append(str(new))
        if len(calls) == 2:
            raise PermissionError("read-only")
        real_rename(old, new)

    monkeypatch.setattr(
        "cloudsync_gui.infrastructure.conflict_files.os.rename", rename_once
    )
    with pytest.raises(PermissionError):
        LocalConflictResolver().resolve(account, found, BOTH)
    monkeypatch.undo()
    assert listing(tmp_path) == before


@pytest.mark.parametrize("missing", ["plan.txt.conflict1", "plan.txt.conflict2"])
def test_a_missing_version_stops_it(
    account: CloudAccount, tmp_path: Path, missing: str
) -> None:
    files(tmp_path, **{"plan.txt.conflict1": "mine", "plan.txt.conflict2": "theirs"})
    (tmp_path / missing).unlink()
    found = conflict("plan.txt", "plan.txt.conflict1", "plan.txt.conflict2")
    with pytest.raises(OSError, match="no longer there"):
        LocalConflictResolver().resolve(account, found, BOTH)


def test_a_link_is_not_a_version(account: CloudAccount, tmp_path: Path) -> None:
    files(tmp_path, **{"plan.txt.conflict2": "theirs"})
    (tmp_path / "plan.txt.conflict1").symlink_to("/etc/hostname")
    found = conflict("plan.txt", "plan.txt.conflict1", "plan.txt.conflict2")
    with pytest.raises(OSError):
        LocalConflictResolver().resolve(account, found, BOTH)


@pytest.mark.parametrize(
    ("local", "online", "possible"),
    [
        ("a.c1", "a.c2", True),
        ("a.c1", None, True),
        ("a.c1", "a", True),
        ("a", "a.c1", True),
        ("a", None, False),  # nothing to rename
        ("a", "a", False),
        (None, "a.c2", False),
    ],
)
def test_what_keep_both_needs(
    local: str | None, online: str | None, possible: bool
) -> None:
    resolver = LocalConflictResolver()
    found = conflict("a", local, online)
    assert resolver.can_resolve(found, BOTH) is possible
    assert not resolver.supports(ConflictChoice.KEEP_LOCAL)
    assert not resolver.can_resolve(found, ConflictChoice.KEEP_LOCAL)
