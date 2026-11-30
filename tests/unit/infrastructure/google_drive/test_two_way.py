"""Regular two-way runs (incremental bisync), with a fake runner."""

import json
import logging
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import CloudAccount, SyncDirection, SyncState
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    MASS_DELETION,
    RECONCILED_MARKER,
    BisyncPolicy,
    GoogleDriveCommandBuilder,
    mark_reconciled,
    sign_in_fingerprint,
)
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    ACCESS_CHECK_FILE,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    MassDeletion,
    conflict_name,
    mass_deletion,
)
from tests.unit.infrastructure.google_drive.test_download import FILES, OK
from tests.unit.infrastructure.google_drive.test_provider import (
    NOW,
    RCLONE,
    REFRESH_TOKEN,
    Harness,
)

SIGN_IN = sign_in_fingerprint(REFRESH_TOKEN)
ABORT_ONLINE = (
    'ERROR : Safety abort: too many deletes (>50%, 5 of 7) on Path2 "/r/". '
    "Run with --force if desired."
)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def reconciled(harness: Harness) -> CloudAccount:
    account = harness.account(SyncDirection.BIDIRECTIONAL)
    harness.sign_in(account)
    local = harness.root / "GoogleDrive"
    local.mkdir()
    workdir = harness.store.prepare_workdir(account.id)
    mark_reconciled(workdir, local, "gdrive:/", SIGN_IN, NOW)
    return account


class TestOutput:
    def test_mass_deletion_online(self) -> None:
        assert mass_deletion(ABORT_ONLINE) == MassDeletion(
            percent=50, count=5, total=7, found_locally=False
        )

    def test_mass_deletion_on_this_computer(self) -> None:
        line = 'ERROR : Safety abort: too many deletes (>10%, 3 of 4) on Path1 "/l".'
        deletion = mass_deletion(line)
        assert deletion is not None
        assert deletion.found_locally
        assert deletion.percent == 10

    @pytest.mark.parametrize(
        "line",
        ["NOTICE: Failed to bisync: too many deletes", "INFO  : deleted f.txt", ""],
    )
    def test_other_lines_are_no_mass_deletion(self, line: str) -> None:
        assert mass_deletion(line) is None

    def test_conflict_name(self) -> None:
        line = (
            "NOTICE: - WARNING  New or changed in both paths       - notes/plan b.txt"
        )
        assert conflict_name(line) == "notes/plan b.txt"
        assert conflict_name("NOTICE: - Path1    Renaming Path1 copy - x") is None


def test_colours_are_off_for_every_command() -> None:
    builder = GoogleDriveCommandBuilder(RCLONE)
    specs = [
        builder.about(FILES),
        builder.upload(FILES, Path("/l"), PurePosixPath("/")),
        builder.bisync(
            FILES,
            Path("/l"),
            PurePosixPath("/"),
            workdir=Path("/w"),
            local_backup_dir=Path("/b"),
        ),
    ]
    for spec in specs:
        assert "--color=NEVER" in spec.arguments


class TestRegularRuns:
    def test_runs_incremental_bisync(self, harness: Harness) -> None:
        account = reconciled(harness)
        harness.provider.sync_now(account)

        arguments = harness.runner.last.spec.arguments
        start = arguments.index("bisync")
        assert arguments[start : start + 5] == (
            "bisync",
            str(harness.root / "GoogleDrive"),
            "gdrive:/",
            "--workdir",
            str(harness.store.workdir(account.id)),
        )
        # The policy, then the check of the check file on both sides.
        expected = (
            *BisyncPolicy().options(),
            "--check-access",
            "--check-filename",
            ACCESS_CHECK_FILE,
        )
        assert arguments[-len(expected) :] == expected
        assert "--resync" not in arguments
        assert "--resync-mode" not in arguments
        assert harness.provider.get_status(account).state is SyncState.SYNCING

    def test_start_sync_runs_once_as_well(self, harness: Harness) -> None:
        account = reconciled(harness)
        harness.provider.start_sync(account)
        assert "bisync" in harness.runner.last.spec.arguments

    def test_success_stops_with_the_time(self, harness: Harness) -> None:
        account = reconciled(harness)
        marker = harness.store.workdir(account.id) / RECONCILED_MARKER
        before = marker.read_text()
        harness.provider.sync_now(account)
        harness.runner.last.finish(OK)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.STOPPED
        assert status.last_sync_at == NOW
        assert marker.read_text() == before  # only reconciliations write it
        assert json.loads(before)["local"] == str(harness.root / "GoogleDrive")

    def test_conflicts_are_logged(
        self, harness: Harness, caplog: pytest.LogCaptureFixture
    ) -> None:
        account = reconciled(harness)
        harness.provider.sync_now(account)
        run = harness.runner.last
        run.emit(
            "NOTICE: - WARNING  New or changed in both paths - plan.txt",
            OutputStream.STDERR,
        )
        with caplog.at_level(logging.WARNING):
            run.finish(OK)
        assert "plan.txt" in caplog.text
        assert harness.provider.get_status(account).state is SyncState.STOPPED

    def test_mass_deletion_is_explained(self, harness: Harness) -> None:
        account = reconciled(harness)
        harness.provider.sync_now(account)
        run = harness.runner.last
        run.emit(ABORT_ONLINE, OutputStream.STDERR)
        run.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL,
                exit_code=1,  # what v1.76.0 returns for this abort
                error_output=("NOTICE: Failed to bisync: too many deletes",),
            )
        )
        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert status.error_message == MASS_DELETION.format(
            count=5,
            total=7,
            percent=50,
            found="in Google Drive",
            other="on this computer",
        )
        assert "disappeared in Google Drive" in (status.error_message or "")
        assert not status.reconciliation_required

    def test_other_failures_name_the_operation(self, harness: Harness) -> None:
        account = reconciled(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=7)
        )
        assert harness.provider.get_status(account).error_message == (
            "The two-way synchronization failed with an error that retrying cannot fix."
        )

    def test_stopped_run_puts_moved_files_back(self, harness: Harness) -> None:
        account = reconciled(harness)
        harness.provider.sync_now(account)
        run = harness.runner.last
        arguments = run.spec.arguments
        backup = Path(arguments[arguments.index("--backup-dir1") + 1])
        backup.mkdir()
        (backup / "draft.txt").write_text("local draft")

        harness.provider.stop_sync(account)
        run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))

        assert (harness.root / "GoogleDrive" / "draft.txt").read_text() == (
            "local draft"
        )
        assert harness.provider.get_status(account).state is SyncState.STOPPED

    def test_lock_and_leftover_checks_apply(self, tmp_path: Path) -> None:
        first, second = Harness(tmp_path), Harness(tmp_path)
        account = reconciled(first)
        first.provider.sync_now(account)
        second.provider.sync_now(account)
        assert "another CloudSync GUI window" in (
            second.provider.get_status(account).error_message or ""
        )
        assert second.runner.runs == []


def test_changing_export_format_requires_a_full_comparison(harness: Harness) -> None:
    from dataclasses import replace

    from cloudsync_gui.domain.models import GoogleExportFormat

    account = reconciled(harness)
    changed = replace(
        account,
        sync_target=replace(
            account.sync_target, google_export_format=GoogleExportFormat.OPEN_DOCUMENT
        ),
    )
    harness.provider.sync_now(changed)
    status = harness.provider.get_status(changed)
    assert status.reconciliation_required
    assert status.error_message is not None
    assert "formats changed" in status.error_message
    harness.provider.reconcile(changed)
    args = harness.runner.last.spec.arguments
    assert args[args.index("--drive-export-formats") + 1] == "odt,ods,odp,svg"
    assert "--resync" in args
    harness.runner.last.finish(OK)
    harness.provider.sync_now(changed)
    next_args = harness.runner.last.spec.arguments
    assert "--resync" not in next_args
    assert next_args[next_args.index("--drive-export-formats") + 1] == "odt,ods,odp,svg"


@pytest.mark.parametrize(
    "direction", [SyncDirection.DOWNLOAD_ONLY, SyncDirection.UPLOAD_ONLY]
)
def test_one_way_uses_selected_export_format(
    harness: Harness, direction: SyncDirection
) -> None:
    from dataclasses import replace

    from cloudsync_gui.domain.models import GoogleExportFormat
    from cloudsync_gui.infrastructure.providers.google_drive.config import DriveScope

    account = harness.account(direction)
    account = replace(
        account,
        sync_target=replace(
            account.sync_target, google_export_format=GoogleExportFormat.LINKS
        ),
    )
    harness.sign_in(
        account,
        DriveScope.READ_ONLY
        if direction is SyncDirection.DOWNLOAD_ONLY
        else DriveScope.FULL,
    )
    (harness.root / "GoogleDrive").mkdir()
    harness.provider.sync_now(account)
    args = harness.runner.last.spec.arguments
    assert args[args.index("--drive-export-formats") + 1] == "desktop"
