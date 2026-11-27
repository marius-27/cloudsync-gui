"""The initial reconciliation (bisync --resync): command, marker, provider."""

import json
import stat
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import CloudAccount, SyncDirection, SyncState
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.google_drive import (
    NOT_TWO_WAY,
    RECONCILED_MARKER,
    RECONCILIATION_REQUIRED,
    REQUIRED_BISYNC_OPTIONS,
    RESYNC_MODE,
    BisyncPolicy,
    GoogleDriveCommandBuilder,
    is_reconciled,
    mark_reconciled,
    sign_in_fingerprint,
)
from tests.unit.infrastructure.google_drive.test_download import FILES, OK
from tests.unit.infrastructure.google_drive.test_provider import (
    NOW,
    RCLONE,
    REFRESH_TOKEN,
    Harness,
)

LOCAL = Path("/home/u/Drive")
SIGN_IN = sign_in_fingerprint(REFRESH_TOKEN)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def two_way(harness: Harness) -> CloudAccount:
    account = harness.account(SyncDirection.BIDIRECTIONAL)
    harness.sign_in(account)
    (harness.root / "GoogleDrive").mkdir()
    return account


class TestReconcileCommand:
    def arguments(self) -> tuple[str, ...]:
        spec = GoogleDriveCommandBuilder(RCLONE).reconcile(
            FILES,
            LOCAL,
            PurePosixPath("/Work"),
            workdir=Path("/state/bisync"),
            local_backup_dir=Path("/data/backups/run"),
        )
        return spec.arguments

    def test_regular_bisync_plus_resync_newer(self) -> None:
        arguments = self.arguments()
        assert arguments[-3:] == ("--resync", "--resync-mode", "newer")
        assert RESYNC_MODE == "newer"  # D15
        start = arguments.index("bisync")
        assert arguments[start + 7 : -3] == BisyncPolicy().options()

    def test_never_force(self) -> None:
        assert "--force" not in self.arguments()

    def test_resync_options_are_checked_at_detection(self) -> None:
        assert {"--resync", "--resync-mode"} <= set(REQUIRED_BISYNC_OPTIONS)

    def test_regular_runs_never_carry_resync(self) -> None:
        spec = GoogleDriveCommandBuilder(RCLONE).bisync(
            FILES,
            LOCAL,
            PurePosixPath("/Work"),
            workdir=Path("/state/bisync"),
            local_backup_dir=Path("/data/backups/run"),
        )
        assert "--resync" not in spec.arguments
        assert "--resync-mode" not in spec.arguments


class TestMarker:
    def test_missing_means_not_reconciled(self, tmp_path: Path) -> None:
        assert not is_reconciled(tmp_path, LOCAL, "gdrive:/Work", SIGN_IN)

    def test_written_marker_counts_for_its_pair_only(self, tmp_path: Path) -> None:
        mark_reconciled(tmp_path, LOCAL, "gdrive:/Work", SIGN_IN, NOW)

        assert is_reconciled(tmp_path, LOCAL, "gdrive:/Work", SIGN_IN)
        assert not is_reconciled(
            tmp_path, Path("/home/u/Other"), "gdrive:/Work", SIGN_IN
        )
        assert not is_reconciled(tmp_path, LOCAL, "gdrive:/Elsewhere", SIGN_IN)
        marker = tmp_path / RECONCILED_MARKER
        assert stat.S_IMODE(marker.stat().st_mode) == 0o600
        assert json.loads(marker.read_text())["reconciled_at"] == NOW.isoformat()

    def test_counts_for_its_sign_in_only(self, tmp_path: Path) -> None:
        mark_reconciled(tmp_path, LOCAL, "gdrive:/Work", SIGN_IN, NOW)
        other = sign_in_fingerprint("1//another-google-user")
        assert not is_reconciled(tmp_path, LOCAL, "gdrive:/Work", other)

    def test_keeps_no_copy_of_the_token(self, tmp_path: Path) -> None:
        mark_reconciled(tmp_path, LOCAL, "gdrive:/Work", SIGN_IN, NOW)
        text = (tmp_path / RECONCILED_MARKER).read_text()
        assert REFRESH_TOKEN not in text
        assert sign_in_fingerprint(REFRESH_TOKEN) == SIGN_IN
        assert len(SIGN_IN) == 64

    @pytest.mark.parametrize("content", ["not json", "[1, 2]", '{"local": 3}', ""])
    def test_damaged_marker_means_not_reconciled(
        self, tmp_path: Path, content: str
    ) -> None:
        (tmp_path / RECONCILED_MARKER).write_text(content)
        assert not is_reconciled(tmp_path, LOCAL, "gdrive:/Work", SIGN_IN)


class TestProviderReconciliation:
    def test_two_way_waits_for_consent(self, harness: Harness) -> None:
        account = two_way(harness)
        harness.provider.sync_now(account)

        status = harness.provider.get_status(account)
        assert status.reconciliation_required
        assert status.error_message == RECONCILIATION_REQUIRED
        assert harness.runner.runs == []

    def test_reconcile_runs_bisync_resync(self, harness: Harness) -> None:
        account = two_way(harness)
        harness.provider.reconcile(account)

        arguments = harness.runner.last.spec.arguments
        workdir = harness.store.workdir(account.id)
        start = arguments.index("bisync")
        assert arguments[start : start + 6] == (
            "bisync",
            str(harness.root / "GoogleDrive"),
            "gdrive:/",
            "--workdir",
            str(workdir),
            "--backup-dir1",
        )
        assert Path(arguments[start + 6]).parent == harness.backup_root / "work"
        assert arguments[-2:] == ("--resync-mode", "newer")
        assert stat.S_IMODE(workdir.stat().st_mode) == 0o700
        assert harness.provider.get_status(account).state is SyncState.SYNCING

    def test_success_marks_the_pair_and_stops(self, harness: Harness) -> None:
        account = two_way(harness)
        harness.provider.reconcile(account)
        harness.runner.last.finish(OK)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.STOPPED
        assert status.last_sync_at == NOW
        assert is_reconciled(
            harness.store.workdir(account.id),
            harness.root / "GoogleDrive",
            "gdrive:/",
            SIGN_IN,
        )
        # Regular runs follow, without asking again and without --resync.
        harness.provider.sync_now(account)
        assert harness.provider.get_status(account).state is SyncState.SYNCING
        arguments = harness.runner.last.spec.arguments
        assert "bisync" in arguments
        assert "--resync" not in arguments

    def test_another_folder_needs_its_own_reconciliation(
        self, harness: Harness
    ) -> None:
        account = two_way(harness)
        harness.provider.reconcile(account)
        harness.runner.last.finish(OK)

        moved = CloudAccount(
            id=account.id,
            display_name=account.display_name,
            provider=account.provider,
            sync_target=type(account.sync_target)(
                local_path=account.sync_target.local_path,
                remote_path=PurePosixPath("/Elsewhere"),
            ),
        )
        harness.provider.sync_now(moved)
        assert harness.provider.get_status(moved).reconciliation_required

    def test_failure_does_not_mark(self, harness: Harness) -> None:
        account = two_way(harness)
        harness.provider.reconcile(account)
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=7)
        )
        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert status.error_message == (
            "The first two-way synchronization failed with an error that "
            "retrying cannot fix."
        )
        harness.provider.sync_now(account)
        assert harness.provider.get_status(account).reconciliation_required

    def test_stopped_run_puts_moved_files_back(self, harness: Harness) -> None:
        account = two_way(harness)
        harness.provider.reconcile(account)
        run = harness.runner.last
        backup = Path(run.spec.arguments[run.spec.arguments.index("--backup-dir1") + 1])
        backup.mkdir()
        (backup / "notes.txt").write_text("local version")

        harness.provider.stop_sync(account)
        run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))

        assert (harness.root / "GoogleDrive" / "notes.txt").read_text() == (
            "local version"
        )
        assert harness.provider.get_status(account).state is SyncState.STOPPED

    def test_unrecordable_success_asks_again(self, harness: Harness) -> None:
        account = two_way(harness)
        harness.provider.reconcile(account)
        workdir = harness.store.workdir(account.id)
        (workdir / RECONCILED_MARKER).mkdir()  # cannot be written as a file

        harness.runner.last.finish(OK)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert "could not be recorded" in (status.error_message or "")
        assert status.last_sync_at == NOW

    @pytest.mark.parametrize(
        "direction", [SyncDirection.DOWNLOAD_ONLY, SyncDirection.UPLOAD_ONLY]
    )
    def test_one_way_accounts_have_none(
        self, harness: Harness, direction: SyncDirection
    ) -> None:
        account = harness.account(direction)
        harness.sign_in(account)
        harness.provider.reconcile(account)
        assert harness.provider.get_status(account).error_message == NOT_TWO_WAY
        assert harness.runner.runs == []

    def test_missing_local_folder_runs_nothing(self, harness: Harness) -> None:
        account = harness.account(SyncDirection.BIDIRECTIONAL)
        harness.sign_in(account)
        harness.provider.reconcile(account)
        message = harness.provider.get_status(account).error_message or ""
        assert "does not exist" in message
        assert harness.runner.runs == []

    def test_not_twice_at_once(self, harness: Harness) -> None:
        account = two_way(harness)
        harness.provider.reconcile(account)
        harness.provider.reconcile(account)
        assert len(harness.runner.runs) == 1
