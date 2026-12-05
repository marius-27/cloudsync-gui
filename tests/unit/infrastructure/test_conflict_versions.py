"""Keeping one version and moving the other into the backups (D32)."""

import errno
import os
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import CloudAccount, ConflictChoice, SyncConflict
from cloudsync_gui.infrastructure.conflict_files import LocalConflictResolver

FOUND = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 1, 13, 0, tzinfo=UTC)
RUN = NOW.astimezone().strftime("%Y-%m-%d_%H-%M-%S")
LOCAL = ConflictChoice.KEEP_LOCAL
ONLINE = ConflictChoice.KEEP_ONLINE


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    return tmp_path / "Drive"


@pytest.fixture
def backups(tmp_path: Path) -> Path:
    return tmp_path / "backups"


@pytest.fixture
def account(google_account: CloudAccount, folder: Path) -> CloudAccount:
    return replace(
        google_account,
        sync_target=replace(google_account.sync_target, local_path=folder),
    )


def files(root: Path, contents: dict[str, str]) -> None:
    for name, text in contents.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


def listing(root: Path) -> dict[str, str]:
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): p.read_text()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def conflict(path: str, local: str | None, online: str | None) -> SyncConflict:
    return SyncConflict(
        account_id="work",  # type: ignore[arg-type]
        path=PurePosixPath(path),
        detected_at=FOUND,
        local_copy=None if local is None else PurePosixPath(local),
        online_copy=None if online is None else PurePosixPath(online),
    )


def resolve(
    account: CloudAccount, backups: Path, found: SyncConflict, choice: ConflictChoice
) -> None:
    LocalConflictResolver(backups, clock=lambda: NOW).resolve(account, found, choice)


BISYNC = (
    {"Docs/plan.txt.conflict1": "mine", "Docs/plan.txt.conflict2": "theirs"},
    conflict("Docs/plan.txt", "Docs/plan.txt.conflict1", "Docs/plan.txt.conflict2"),
)
ONLINE_WON = (
    {"plan.txt": "theirs", "plan.txt.conflict1": "mine"},
    conflict("plan.txt", "plan.txt.conflict1", "plan.txt"),
)
LOCAL_WON = (
    {"plan.txt": "mine", "plan.txt.conflict1": "theirs"},
    conflict("plan.txt", "plan.txt", "plan.txt.conflict1"),
)
ONEDRIVE = (
    {"plan.txt": "theirs", "plan-pc-safeBackup-0001.txt": "mine"},
    conflict("plan.txt", "plan-pc-safeBackup-0001.txt", "plan.txt"),
)


@pytest.mark.parametrize(
    ("case", "choice", "kept", "aside"),
    [
        (
            BISYNC,
            LOCAL,
            {"Docs/plan.txt": "mine"},
            {"Docs/plan.txt.conflict2": "theirs"},
        ),
        (
            BISYNC,
            ONLINE,
            {"Docs/plan.txt": "theirs"},
            {"Docs/plan.txt.conflict1": "mine"},
        ),
        (ONLINE_WON, LOCAL, {"plan.txt": "mine"}, {"plan.txt": "theirs"}),
        (ONLINE_WON, ONLINE, {"plan.txt": "theirs"}, {"plan.txt.conflict1": "mine"}),
        (LOCAL_WON, LOCAL, {"plan.txt": "mine"}, {"plan.txt.conflict1": "theirs"}),
        (LOCAL_WON, ONLINE, {"plan.txt": "theirs"}, {"plan.txt": "mine"}),
        (ONEDRIVE, LOCAL, {"plan.txt": "mine"}, {"plan.txt": "theirs"}),
        (
            ONEDRIVE,
            ONLINE,
            {"plan.txt": "theirs"},
            {"plan-pc-safeBackup-0001.txt": "mine"},
        ),
    ],
)
def test_one_version_kept_the_other_set_aside(
    account: CloudAccount,
    folder: Path,
    backups: Path,
    case: tuple[dict[str, str], SyncConflict],
    choice: ConflictChoice,
    kept: dict[str, str],
    aside: dict[str, str],
) -> None:
    contents, found = case
    files(folder, contents)
    resolve(account, backups, found, choice)
    assert listing(folder) == kept
    assert listing(backups / account.id / RUN) == aside


def test_deleted_online_keep_this_computers(
    account: CloudAccount, folder: Path, backups: Path
) -> None:
    files(folder, {"old-pc-safeBackup-0001.txt": "mine"})
    found = conflict("old.txt", "old-pc-safeBackup-0001.txt", None)
    resolve(account, backups, found, LOCAL)
    assert listing(folder) == {"old.txt": "mine"}
    assert listing(backups) == {}


def test_deleted_online_accept_the_deletion(
    account: CloudAccount, folder: Path, backups: Path
) -> None:
    files(folder, {"old-pc-safeBackup-0001.txt": "mine"})
    found = conflict("old.txt", "old-pc-safeBackup-0001.txt", None)
    resolve(account, backups, found, ONLINE)
    assert listing(folder) == {}
    assert listing(backups / account.id / RUN) == {"old-pc-safeBackup-0001.txt": "mine"}


def test_a_new_file_at_the_name_stops_it(
    account: CloudAccount, folder: Path, backups: Path
) -> None:
    contents, found = BISYNC
    files(folder, {**contents, "Docs/plan.txt": "new"})
    before = listing(folder)
    with pytest.raises(FileExistsError):
        resolve(account, backups, found, LOCAL)
    assert listing(folder) == before
    assert listing(backups) == {}


def test_moving_to_another_disk_copies_then_removes(
    account: CloudAccount, folder: Path, backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    contents, found = ONEDRIVE
    files(folder, contents)
    real_rename = os.rename

    def rename(source: Path, target: Path) -> None:
        if str(backups) in str(target):
            raise OSError(errno.EXDEV, "Invalid cross-device link")
        real_rename(source, target)

    monkeypatch.setattr("cloudsync_gui.infrastructure.conflict_files.os.rename", rename)
    resolve(account, backups, found, ONLINE)
    assert listing(folder) == {"plan.txt": "theirs"}
    assert listing(backups / account.id / RUN) == {
        "plan-pc-safeBackup-0001.txt": "mine"
    }


def test_a_failed_second_step_brings_the_first_back(
    account: CloudAccount, folder: Path, backups: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    contents, found = BISYNC
    files(folder, contents)
    before = listing(folder)
    real_rename = os.rename
    calls: list[Path] = []

    def rename(source: Path, target: Path) -> None:
        calls.append(target)
        if len(calls) == 2:
            raise PermissionError("read-only")
        real_rename(source, target)

    monkeypatch.setattr("cloudsync_gui.infrastructure.conflict_files.os.rename", rename)
    with pytest.raises(PermissionError):
        resolve(account, backups, found, LOCAL)
    monkeypatch.undo()
    assert listing(folder) == before
    assert listing(backups) == {}


@pytest.mark.parametrize(
    ("local", "online", "keep_local", "keep_online"),
    [
        ("a.c1", "a.c2", True, True),
        ("a.c1", "a", True, True),
        ("a", "a.c1", True, True),
        ("a.c1", None, True, True),  # deleted online
        ("a", None, False, True),  # nothing to restore; can only be set aside
        ("a", "a", False, False),
        (None, "a.c2", False, False),
    ],
)
def test_what_each_choice_needs(
    local: str | None, online: str | None, keep_local: bool, keep_online: bool
) -> None:
    resolver = LocalConflictResolver(Path("/tmp/unused"))
    found = conflict("a", local, online)
    assert resolver.can_resolve(found, LOCAL) is keep_local
    assert resolver.can_resolve(found, ONLINE) is keep_online
    assert all(resolver.supports(choice) for choice in ConflictChoice)
