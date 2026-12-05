"""A OneDrive account's first two-way run merges both sides: confirmed first."""

from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import CloudAccount, SyncDirection, SyncState
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    DATABASE_FILE_NAME,
    OneDriveConfig,
    OneDriveConfigStore,
)
from tests.onedrive_database import create_client_database
from tests.unit.infrastructure.onedrive.test_provider import Harness

SUCCEEDED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in(first_two_way_done=False)
    return harness


def with_direction(account: CloudAccount, direction: SyncDirection) -> CloudAccount:
    return replace(
        account, sync_target=replace(account.sync_target, direction=direction)
    )


@pytest.mark.parametrize("command", ["start_sync", "sync_now"])
def test_nothing_runs_before_the_user_confirms(harness: Harness, command: str) -> None:
    getattr(harness.provider, command)(harness.account)
    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.reconciliation_required
    assert not status.sign_in_required
    assert "confirmed" in (status.error_message or "")
    assert harness.runner.runs == []


def test_the_confirmed_run_synchronizes_once(harness: Harness) -> None:
    harness.provider.reconcile(harness.account)
    arguments = list(harness.runner.last.spec.arguments)
    assert "--sync" in arguments
    assert "--monitor" not in arguments
    assert "--resync" not in arguments

    # The client keeps its record of what it synchronized.
    create_client_database(harness.store.config_dir(harness.account.id))
    harness.runner.last.finish(SUCCEEDED)
    assert harness.state() is SyncState.STOPPED
    harness.provider.start_sync(harness.account)  # the monitor may follow
    assert "--monitor" in harness.runner.last.spec.arguments


@pytest.mark.parametrize(
    "result",
    [
        ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1),
        ProcessResult(exit_status=ExitStatus.STOPPED, exit_code=0),
        ProcessResult(exit_status=ExitStatus.CRASHED, exit_code=None),
    ],
)
def test_an_unfinished_first_run_must_be_confirmed_again(
    harness: Harness, result: ProcessResult
) -> None:
    harness.provider.reconcile(harness.account)
    harness.runner.last.finish(result)
    harness.provider.start_sync(harness.account)
    assert harness.status().reconciliation_required
    assert len(harness.runner.runs) == 1


def test_signing_in_comes_first(tmp_path: Path) -> None:
    harness = Harness(tmp_path)  # not signed in at all
    harness.provider.start_sync(harness.account)
    assert harness.status().sign_in_required
    assert not harness.status().reconciliation_required


@pytest.mark.parametrize(
    "direction", [SyncDirection.DOWNLOAD_ONLY, SyncDirection.UPLOAD_ONLY]
)
def test_one_way_accounts_need_no_confirmation(
    harness: Harness, direction: SyncDirection
) -> None:
    harness.account = with_direction(harness.account, direction)
    harness.provider.start_sync(harness.account)
    assert harness.state() is SyncState.STARTING
    assert "--monitor" in harness.runner.last.spec.arguments


def test_after_a_one_way_period_two_way_is_confirmed_again(harness: Harness) -> None:
    harness.provider.reconcile(harness.account)
    harness.runner.last.finish(SUCCEEDED)

    two_way = harness.account
    harness.account = with_direction(two_way, SyncDirection.DOWNLOAD_ONLY)
    harness.provider.sync_now(harness.account)
    harness.runner.last.finish(SUCCEEDED)

    harness.account = two_way
    harness.provider.sync_now(harness.account)
    assert harness.status().reconciliation_required


def test_a_confirmed_run_of_a_one_way_account_is_a_plain_run(
    harness: Harness,
) -> None:
    harness.account = with_direction(harness.account, SyncDirection.DOWNLOAD_ONLY)
    harness.provider.reconcile(harness.account)
    harness.runner.last.finish(SUCCEEDED)
    assert not harness.store.is_two_way_ready(
        harness.account.id, harness.account.sync_target.local_path
    )


# --- the record kept in the account's configuration directory --------------------


def test_the_record_belongs_to_one_folder(tmp_path: Path) -> None:
    store = OneDriveConfigStore(tmp_path)
    account_id = Harness(tmp_path).account.id
    store.config_dir(account_id).mkdir(parents=True)
    store.mark_two_way_ready(account_id, tmp_path / "OneDrive")
    assert store.is_two_way_ready(account_id, tmp_path / "OneDrive")
    assert not store.is_two_way_ready(account_id, tmp_path / "Elsewhere")
    store.forget_two_way(account_id)
    assert not store.is_two_way_ready(account_id, tmp_path / "OneDrive")
    store.forget_two_way(account_id)  # twice is fine


@pytest.mark.parametrize(
    ("previous", "migrated"),
    [
        ('sync_dir = "{folder}"\n', True),  # already two-way before
        ('sync_dir = "{folder}"\ndownload_only = "true"\n', False),
        ('sync_dir = "{folder}"\nupload_only = "true"\n', False),
        # Written by this version: its first two-way run was not confirmed.
        ('sync_dir = "{folder}"\nbypass_data_preservation = "false"\n', False),
    ],
)
def test_accounts_already_two_way_are_not_asked_again(
    tmp_path: Path, previous: str, migrated: bool
) -> None:
    store = OneDriveConfigStore(tmp_path / "config")
    harness = Harness(tmp_path)
    folder = harness.account.sync_target.local_path
    directory = store.config_dir(harness.account.id)
    directory.mkdir(parents=True)
    (directory / "config").write_text(previous.format(folder=folder))
    (directory / DATABASE_FILE_NAME).write_text("synchronized before")

    store.write(harness.account.id, OneDriveConfig.for_account(harness.account))
    assert store.is_two_way_ready(harness.account.id, folder) is migrated


def test_a_never_synchronized_account_is_not_migrated(tmp_path: Path) -> None:
    store = OneDriveConfigStore(tmp_path / "config")
    harness = Harness(tmp_path)
    store.write(harness.account.id, OneDriveConfig.for_account(harness.account))
    store.write(harness.account.id, OneDriveConfig.for_account(harness.account))
    assert not store.is_two_way_ready(
        harness.account.id, harness.account.sync_target.local_path
    )


def test_a_new_folder_is_not_taken_as_already_merged(tmp_path: Path) -> None:
    store = OneDriveConfigStore(tmp_path / "config")
    harness = Harness(tmp_path)
    directory = store.config_dir(harness.account.id)
    directory.mkdir(parents=True)
    (directory / "config").write_text(f'sync_dir = "{tmp_path / "Old"}"\n')
    (directory / DATABASE_FILE_NAME).write_text("synchronized before")

    store.write(harness.account.id, OneDriveConfig.for_account(harness.account))
    assert not store.is_two_way_ready(
        harness.account.id, harness.account.sync_target.local_path
    )
