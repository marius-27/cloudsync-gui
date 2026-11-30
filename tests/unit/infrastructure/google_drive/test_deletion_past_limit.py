"""Google two-way runs past the deletion limit, once confirmed (D23)."""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import SyncDirection, SyncState
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleDriveCommandBuilder,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    NOTHING_TO_FORCE,
)
from tests.unit.infrastructure.google_drive.test_download import FILES, OK
from tests.unit.infrastructure.google_drive.test_provider import RCLONE, Harness
from tests.unit.infrastructure.google_drive.test_two_way import (
    ABORT_ONLINE,
    reconciled,
)

STOPPED_AT_LIMIT = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def test_a_mass_deletion_can_be_confirmed(harness: Harness) -> None:
    account = reconciled(harness)
    harness.provider.sync_now(account)
    harness.runner.last.emit(ABORT_ONLINE, OutputStream.STDERR)
    harness.runner.last.finish(STOPPED_AT_LIMIT)
    status = harness.provider.get_status(account)
    assert status.state is SyncState.ERROR
    assert status.deletion_limit_exceeded


def test_other_failures_cannot_be_forced(harness: Harness) -> None:
    account = reconciled(harness)
    harness.provider.sync_now(account)
    harness.runner.last.finish(STOPPED_AT_LIMIT)
    assert not harness.provider.get_status(account).deletion_limit_exceeded


def test_only_the_confirmed_run_carries_force(harness: Harness) -> None:
    account = reconciled(harness)
    harness.provider.sync_past_deletion_limit(account)
    forced = harness.runner.last.spec.arguments
    assert forced[forced.index("bisync") :].count("--force") == 1
    # Everything else protecting the run stays.
    assert "--max-delete" in forced
    assert "--check-access" in forced
    assert "--backup-dir1" in forced
    assert "--resync" not in forced
    harness.runner.last.finish(OK)
    assert harness.provider.get_status(account).state is SyncState.STOPPED

    harness.provider.sync_now(account)
    assert "--force" not in harness.runner.last.spec.arguments


@pytest.mark.parametrize(
    "direction", [SyncDirection.DOWNLOAD_ONLY, SyncDirection.UPLOAD_ONLY]
)
def test_one_way_accounts_delete_nothing_and_are_never_forced(
    harness: Harness, direction: SyncDirection
) -> None:
    account = harness.account(direction)
    harness.sign_in(account)
    (harness.root / "GoogleDrive").mkdir()
    harness.provider.sync_past_deletion_limit(account)
    assert harness.runner.runs == []
    assert harness.provider.get_status(account).error_message == NOTHING_TO_FORCE


def test_a_pair_never_reconciled_is_never_forced(harness: Harness) -> None:
    account = harness.account(SyncDirection.BIDIRECTIONAL)
    harness.sign_in(account)
    (harness.root / "GoogleDrive").mkdir()
    harness.provider.sync_past_deletion_limit(account)
    assert harness.runner.runs == []
    assert harness.provider.get_status(account).reconciliation_required


def test_force_is_refused_everywhere_else(tmp_path: Path) -> None:
    builder = GoogleDriveCommandBuilder(RCLONE)
    files = FILES
    local, workdir, backups = tmp_path / "l", tmp_path / "w", tmp_path / "b"
    regular = builder.bisync(
        files, local, PurePosixPath("/"), workdir=workdir, local_backup_dir=backups
    )
    assert "--force" not in regular.arguments
    reconciliation = builder.reconcile(
        files, local, PurePosixPath("/"), workdir=workdir, local_backup_dir=backups
    )
    assert "--force" not in reconciliation.arguments
    with pytest.raises(RuntimeError, match="destructive"):
        builder._spec(files, ["copy", "a", "b", "--force"])
