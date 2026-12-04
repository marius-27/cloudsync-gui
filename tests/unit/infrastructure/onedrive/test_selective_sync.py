"""OneDrive accounts synchronizing only some folders (D26, D28)."""

from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import (
    PreviewFailure,
    SelectiveSync,
    SyncDirection,
    SyncPreview,
    SyncState,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.onedrive import OneDriveCommandBuilder
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    SYNC_LIST_FILE_NAME,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    SELECTION_CHANGED,
)
from tests.onedrive_database import create_client_database
from tests.unit.infrastructure.onedrive.test_provider import Harness

OK = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
STOPPED = ProcessResult(exit_status=ExitStatus.STOPPED)
FAILED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1)
WORK = SelectiveSync.only(["Work"])


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    return harness


@pytest.fixture
def new_account(tmp_path: Path) -> Harness:
    """Never synchronized: no database yet. One-way, so its first run needs
    no confirmation (a two-way one with a database is ``harness``)."""
    harness = Harness(tmp_path)
    harness.sign_in(first_two_way_done=False)
    target = replace(harness.account.sync_target, direction=SyncDirection.DOWNLOAD_ONLY)
    harness.account = replace(harness.account, sync_target=target)
    return harness


def choose(harness: Harness, selection: SelectiveSync) -> None:
    target = replace(harness.account.sync_target, selection=selection)
    harness.account = replace(harness.account, sync_target=target)


def synced(harness: Harness) -> None:
    """The client has run before: it has a database."""
    create_client_database(harness.store.config_dir(harness.account.id))


def run(
    harness: Harness, command: str = "sync_now", result: ProcessResult = OK
) -> None:
    getattr(harness.provider, command)(harness.account)
    harness.runner.last.finish(result)


def test_a_new_account_starts_with_its_folders_without_a_resync(
    new_account: Harness,
) -> None:
    harness = new_account
    choose(harness, WORK)
    harness.provider.sync_now(harness.account)
    arguments = harness.runner.last.spec.arguments
    assert "--resync" not in arguments
    sync_list = harness.store.config_dir(harness.account.id) / SYNC_LIST_FILE_NAME
    assert sync_list.read_text().endswith("/Work\n")


@pytest.mark.parametrize("command", ["sync_now", "start_sync"])
def test_after_a_change_nothing_runs_until_confirmed(
    harness: Harness, command: str
) -> None:
    synced(harness)
    run(harness)  # the rules (everything) are now known to work
    choose(harness, WORK)
    getattr(harness.provider, command)(harness.account)
    assert len(harness.runner.runs) == 1
    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.error_message == SELECTION_CHANGED
    assert status.reconciliation_required


@pytest.mark.parametrize("direction", list(SyncDirection))
def test_the_confirmed_comparison_is_a_resync_then_runs_are_normal(
    harness: Harness, direction: SyncDirection
) -> None:
    harness.account = replace(
        harness.account,
        sync_target=replace(harness.account.sync_target, direction=direction),
    )
    synced(harness)
    run(harness)
    choose(harness, WORK)

    harness.provider.reconcile(harness.account)
    arguments = harness.runner.last.spec.arguments
    assert list(arguments[-4:]) == ["--sync", "--verbose", "--resync", "--resync-auth"]
    harness.runner.last.finish(OK)
    assert harness.state() is SyncState.STOPPED

    harness.provider.sync_now(harness.account)
    assert "--resync" not in harness.runner.last.spec.arguments


def test_a_comparison_stopped_half_way_is_asked_for_again(harness: Harness) -> None:
    synced(harness)
    run(harness)
    choose(harness, WORK)
    harness.provider.reconcile(harness.account)
    harness.runner.last.finish(STOPPED)
    harness.provider.sync_now(harness.account)
    assert harness.status().reconciliation_required


def test_a_failed_comparison_is_asked_for_again(harness: Harness) -> None:
    synced(harness)
    run(harness)
    choose(harness, WORK)
    run(harness, "reconcile", FAILED)
    harness.provider.sync_now(harness.account)
    assert harness.status().reconciliation_required


def test_a_normal_run_stopped_still_counts_its_rules_as_applied(
    new_account: Harness,
) -> None:
    """The client checks its rules when it starts: if it ran, it took them."""
    harness = new_account
    choose(harness, WORK)
    run(harness, "start_sync", STOPPED)  # a new account's monitor, stopped
    synced(harness)
    harness.provider.sync_now(harness.account)
    assert "--resync" not in harness.runner.last.spec.arguments
    assert harness.state() is not SyncState.ERROR


def test_rules_the_client_refused_are_not_counted(new_account: Harness) -> None:
    harness = new_account
    choose(harness, WORK)
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(
        "An application configuration change has been detected where a --resync "
        "is required",
        OutputStream.STDERR,
    )
    harness.runner.last.finish(
        ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=78)
    )
    synced(harness)
    harness.provider.sync_now(harness.account)
    assert harness.status().reconciliation_required


def test_the_preview_shows_the_comparison(harness: Harness) -> None:
    synced(harness)
    run(harness)
    choose(harness, WORK)
    results: list[SyncPreview | PreviewFailure] = []
    harness.provider.preview(harness.account, results.append)
    arguments = harness.runner.last.spec.arguments
    assert {"--dry-run", "--resync", "--resync-auth"} <= set(arguments)


def test_a_name_onedrive_refuses_starts_nothing(harness: Harness) -> None:
    choose(harness, SelectiveSync.only(["a|b"]))
    harness.provider.sync_now(harness.account)
    assert harness.runner.runs == []
    assert "OneDrive does not allow" in (harness.status().error_message or "")


def test_resync_is_only_built_on_request(tmp_path: Path) -> None:
    builder = OneDriveCommandBuilder(Path("/usr/bin/onedrive"))
    for spec in (builder.sync_once(tmp_path), builder.monitor(tmp_path)):
        assert "--resync" not in spec.arguments
        assert "--resync-auth" not in spec.arguments
    with pytest.raises(ValueError, match="cannot be used together"):
        builder.sync_once(tmp_path, force=True, resync=True)


def test_rules_are_not_counted_when_the_client_asked_for_a_resync_and_was_stopped(
    new_account: Harness,
) -> None:
    harness = new_account
    choose(harness, WORK)
    harness.provider.start_sync(harness.account)
    harness.runner.last.emit(
        "A --resync is required to rebuild the local item database."
    )
    harness.runner.last.finish(STOPPED)
    synced(harness)
    harness.provider.sync_now(harness.account)
    assert harness.status().reconciliation_required
