"""OneDrive runs stopped at the deletion limit, and the confirmed run past it (D23)."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import SyncState
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    OneDriveCommandBuilder,
    parse_config,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import is_big_delete
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    DELETION_LIMIT_REACHED,
    SIGN_IN_EXPIRED,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness

# Verbatim from the onedrive v2.5.12 binary.
BIG_DELETE = (
    "ERROR: An attempt to remove a large volume of data from OneDrive has been "
    "detected. Exiting client to preserve your data on Microsoft OneDrive"
)
BIG_DELETE_ADVICE = (
    "ERROR: To delete a large volume of data use --force or increase the config "
    "value 'classify_as_big_delete' to a larger value"
)
FAILED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1)
SUCCEEDED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    return harness


def test_the_clients_refusal_is_recognised() -> None:
    assert is_big_delete(BIG_DELETE)
    assert not is_big_delete(BIG_DELETE_ADVICE)
    assert not is_big_delete("Deleting item from Microsoft OneDrive: a.txt")


@pytest.mark.parametrize("command", ["sync_now", "start_sync"])
def test_a_run_stopped_at_the_limit_is_explained_and_can_be_confirmed(
    harness: Harness, command: str
) -> None:
    getattr(harness.provider, command)(harness.account)
    run = harness.runner.last
    run.emit(BIG_DELETE, OutputStream.STDERR)
    run.emit(BIG_DELETE_ADVICE, OutputStream.STDERR)
    run.finish(FAILED)

    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.error_message == DELETION_LIMIT_REACHED
    assert status.deletion_limit_exceeded
    assert all("--force" not in r.spec.arguments for r in harness.runner.runs)


def test_the_refusal_counts_even_when_the_client_exits_with_0(
    harness: Harness,
) -> None:
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(BIG_DELETE)
    harness.runner.last.finish(SUCCEEDED)
    assert harness.status().deletion_limit_exceeded


def test_stopping_the_run_is_not_a_refusal(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(BIG_DELETE)
    harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert harness.state() is SyncState.STOPPED


def test_an_expired_sign_in_comes_first(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    run = harness.runner.last
    run.emit(BIG_DELETE)
    run.emit("ERROR: Refresh token invalid, use --reauth to authorize the client")
    run.finish(FAILED)
    status = harness.status()
    assert status.sign_in_required
    assert status.error_message == SIGN_IN_EXPIRED
    assert not status.deletion_limit_exceeded


def test_the_confirmed_run_forces_once_and_the_next_does_not(
    harness: Harness,
) -> None:
    harness.provider.sync_now(harness.account)
    harness.runner.last.emit(BIG_DELETE)
    harness.runner.last.finish(FAILED)

    harness.provider.sync_past_deletion_limit(harness.account)
    confdir = harness.store.config_dir(harness.account.id)
    assert list(harness.runner.last.spec.arguments) == [
        "--confdir",
        str(confdir),
        "--sync",
        "--verbose",
        "--force",
    ]
    harness.runner.last.finish(SUCCEEDED)
    assert harness.state() is SyncState.STOPPED

    harness.provider.sync_now(harness.account)
    assert "--force" not in harness.runner.last.spec.arguments


def test_the_forced_run_has_the_same_checks_as_any_other(tmp_path: Path) -> None:
    harness = Harness(tmp_path)  # not signed in
    harness.provider.sync_past_deletion_limit(harness.account)
    assert harness.runner.runs == []
    assert harness.status().sign_in_required


def test_force_is_only_built_on_request(tmp_path: Path) -> None:
    builder = OneDriveCommandBuilder(Path("/usr/bin/onedrive"))
    assert "--force" not in builder.sync_once(tmp_path).arguments
    assert "--force" not in builder.monitor(tmp_path).arguments
    assert "--force" in builder.sync_once(tmp_path, force=True).arguments
    with pytest.raises(ValueError, match="never forced"):
        builder.sync_once(tmp_path, dry_run=True, force=True)


def test_local_deletions_go_to_the_desktops_trash(harness: Harness) -> None:
    harness.provider.sync_now(harness.account)
    confdir = harness.store.config_dir(harness.account.id)
    assert parse_config((confdir / "config").read_text())["use_recycle_bin"] == "true"
