"""Google Drive uploads: the command and the provider, with a fake runner."""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import CloudAccount, SyncDirection, SyncState
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.google_drive import (
    FORBIDDEN_OPTIONS,
    FORBIDDEN_SUBCOMMANDS,
    GoogleDriveCommandBuilder,
)
from tests.unit.infrastructure.google_drive.test_download import FILES, OK
from tests.unit.infrastructure.google_drive.test_provider import NOW, RCLONE, Harness


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def uploader(harness: Harness) -> CloudAccount:
    account = harness.account(SyncDirection.UPLOAD_ONLY)
    harness.sign_in(account)
    (harness.root / "GoogleDrive").mkdir()
    return account


class TestUploadCommand:
    def test_exact_arguments(self) -> None:
        spec = GoogleDriveCommandBuilder(RCLONE).upload(
            FILES, Path("/home/u/My Drive"), PurePosixPath("/Work Files")
        )
        assert spec.arguments[-3:] == ("copy", "/home/u/My Drive", "gdrive:/Work Files")
        assert spec.arguments[:2] == ("--config", "/cfg/work/rclone.conf")
        assert not set(spec.arguments) & (FORBIDDEN_SUBCOMMANDS | FORBIDDEN_OPTIONS)
        assert "--backup-dir" not in spec.arguments  # D14: Drive keeps versions

    def test_relative_local_path_is_refused(self) -> None:
        with pytest.raises(ValueError, match="absolute"):
            GoogleDriveCommandBuilder(RCLONE).upload(
                FILES, Path("Drive"), PurePosixPath("/")
            )

    def test_remote_path_cannot_climb(self) -> None:
        with pytest.raises(ValueError):
            GoogleDriveCommandBuilder(RCLONE).upload(
                FILES, Path("/home/u/Drive"), PurePosixPath("/../x")
            )


class TestProviderUpload:
    def test_runs_rclone_copy_to_drive(self, harness: Harness) -> None:
        account = uploader(harness)
        harness.provider.sync_now(account)

        assert harness.runner.last.spec.arguments[-3:] == (
            "copy",
            str(harness.root / "GoogleDrive"),
            "gdrive:/",
        )
        assert harness.provider.get_status(account).state is SyncState.SYNCING
        # Full access: an upload has to write.
        text = harness.store.config_file(account.id).read_text()
        assert "scope = drive\n" in text

    def test_success_stops_with_the_time_of_the_run(self, harness: Harness) -> None:
        account = uploader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(OK)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.STOPPED
        assert status.last_sync_at == NOW
        assert not harness.backup_root.exists()

    def test_missing_local_folder_starts_nothing(self, harness: Harness) -> None:
        account = harness.account(SyncDirection.UPLOAD_ONLY)
        harness.sign_in(account)
        harness.provider.sync_now(account)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert status.error_message == (
            f"The local folder {harness.root / 'GoogleDrive'} does not exist "
            "or is not available."
        )
        assert harness.runner.runs == []

    def test_a_file_is_not_a_folder(self, harness: Harness) -> None:
        account = harness.account(SyncDirection.UPLOAD_ONLY)
        harness.sign_in(account)
        (harness.root / "GoogleDrive").write_text("not a folder")
        harness.provider.sync_now(account)
        assert harness.runner.runs == []

    def test_stop_ends_stopped(self, harness: Harness) -> None:
        account = uploader(harness)
        harness.provider.sync_now(account)
        harness.provider.stop_sync(account)
        harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
        status = harness.provider.get_status(account)
        assert status.state is SyncState.STOPPED
        assert status.last_sync_at is None

    @pytest.mark.parametrize(
        ("code", "message"),
        [
            (1, "rclone did not accept the upload command."),
            (
                5,
                "The upload failed with a temporary error, such as a lost "
                "connection. Try again later.",
            ),
            (6, "Some files could not be uploaded."),
            (7, "The upload failed with an error that retrying cannot fix."),
            (2, "The upload failed (rclone exit code 2)."),
        ],
    )
    def test_failures_are_described_as_uploads(
        self, harness: Harness, code: int, message: str
    ) -> None:
        account = uploader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=code)
        )
        assert harness.provider.get_status(account).error_message == message

    def test_folder_vanishing_during_the_run(self, harness: Harness) -> None:
        account = uploader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=3)
        )
        assert harness.provider.get_status(account).error_message == (
            f"The local folder {harness.root / 'GoogleDrive'} does not exist "
            "or is not available."
        )
