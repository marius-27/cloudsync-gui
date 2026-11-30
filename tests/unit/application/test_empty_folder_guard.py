"""A folder emptied since the last good run is not synchronized both ways."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from cloudsync_gui.application.errors import EmptyFolderError, LocalFolderError
from cloudsync_gui.application.safety import EmptyFolderGuard
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.folders import holds_files
from tests.fakes import FakeProvider

NOW = datetime(2026, 11, 28, 12, 0, tzinfo=UTC)


class MemoryHistory:
    def __init__(self) -> None:
        self.with_files: set[AccountId] = set()

    def had_files(self, account_id: AccountId) -> bool:
        return account_id in self.with_files

    def remember(self, account_id: AccountId, *, has_files: bool) -> None:
        if has_files:
            self.with_files.add(account_id)
        else:
            self.with_files.discard(account_id)


class World:
    def __init__(self, tmp_path: Path, account: CloudAccount) -> None:
        self.folder = tmp_path / "Drive"
        self.folder.mkdir()
        self.account = replace(
            account,
            sync_target=replace(account.sync_target, local_path=self.folder),
        )
        self.saved = {self.account.id: self.account}
        self.history = MemoryHistory()
        self.guard = EmptyFolderGuard(self.history, holds_files, self.saved.get)

    def succeeded(self, minutes: int = 0) -> None:
        self.guard.on_status(
            SyncStatus(
                account_id=self.account.id,
                last_sync_at=NOW + timedelta(minutes=minutes),
            )
        )

    def set_direction(self, direction: SyncDirection) -> None:
        self.account = replace(
            self.account,
            sync_target=replace(self.account.sync_target, direction=direction),
        )


@pytest.fixture
def world(tmp_path: Path, google_account: CloudAccount) -> World:
    return World(tmp_path, google_account)


def test_a_folder_that_never_had_files_may_be_empty(world: World) -> None:
    assert world.guard.problem(world.account) is None
    world.succeeded()
    assert world.guard.problem(world.account) is None


def test_a_folder_emptied_since_the_last_run_is_refused(world: World) -> None:
    (world.folder / "Thesis").mkdir()
    (world.folder / "Thesis" / "chapter.txt").write_text("text")
    world.succeeded()
    assert world.guard.problem(world.account) is None

    (world.folder / "Thesis" / "chapter.txt").unlink()  # an empty folder stays
    problem = world.guard.problem(world.account)
    assert problem is not None
    assert str(world.folder) in problem
    assert "delete them online" in problem


@pytest.mark.parametrize(
    "direction", [SyncDirection.UPLOAD_ONLY, SyncDirection.DOWNLOAD_ONLY]
)
def test_one_way_runs_never_delete_online(
    world: World, direction: SyncDirection
) -> None:
    (world.folder / "a.txt").write_text("a")
    world.succeeded()
    (world.folder / "a.txt").unlink()
    world.set_direction(direction)
    assert world.guard.problem(world.account) is None


def test_a_missing_folder_is_left_to_the_folder_check(world: World) -> None:
    (world.folder / "a.txt").write_text("a")
    world.succeeded()
    (world.folder / "a.txt").unlink()
    world.folder.rmdir()
    assert world.guard.problem(world.account) is None


def test_emptied_on_purpose_lets_the_next_run_go(world: World) -> None:
    (world.folder / "a.txt").write_text("a")
    world.succeeded()
    (world.folder / "a.txt").unlink()
    world.guard.accept_empty(world.account)
    assert world.guard.problem(world.account) is None


def test_only_successful_runs_are_remembered(world: World) -> None:
    (world.folder / "a.txt").write_text("a")
    failed = SyncStatus(
        account_id=world.account.id, state=SyncState.ERROR, error_message="network"
    )
    world.guard.on_status(failed)
    assert not world.history.had_files(world.account.id)
    world.succeeded()
    assert world.history.had_files(world.account.id)


def test_a_run_is_looked_at_once(world: World) -> None:
    (world.folder / "a.txt").write_text("a")
    world.succeeded()
    (world.folder / "a.txt").unlink()
    world.succeeded()  # the same run reported again (e.g. STOPPED after IDLE)
    assert world.history.had_files(world.account.id)
    world.succeeded(minutes=5)  # a new run, with the folder empty
    assert not world.history.had_files(world.account.id)


def test_removed_accounts_are_ignored(world: World) -> None:
    del world.saved[world.account.id]
    world.succeeded()
    assert world.history.with_files == set()


def test_the_service_refuses_and_says_why(world: World) -> None:
    provider = FakeProvider(ProviderType.GOOGLE_DRIVE)
    sync = SyncService(lambda _: provider, emptied_folder=world.guard.problem)
    (world.folder / "a.txt").write_text("a")
    world.succeeded()
    (world.folder / "a.txt").unlink()
    with pytest.raises(EmptyFolderError, match="is empty") as raised:
        sync.sync_now(world.account)
    assert isinstance(raised.value, LocalFolderError)
    assert provider.calls == []


def test_a_missing_folder_is_reported_as_such_first(world: World) -> None:
    provider = FakeProvider(ProviderType.GOOGLE_DRIVE)
    sync = SyncService(
        lambda _: provider,
        folder_problem=lambda _: "missing",
        emptied_folder=lambda _: "emptied",
    )
    with pytest.raises(LocalFolderError, match="missing") as raised:
        sync.sync_now(world.account)
    assert not isinstance(raised.value, EmptyFolderError)
