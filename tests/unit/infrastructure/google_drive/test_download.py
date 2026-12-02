"""Safe Google Drive downloads: the command, the backups and the provider."""

import stat
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    SyncDirection,
    SyncState,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.processes.inspection import RunningProcess
from cloudsync_gui.infrastructure.providers.google_drive import (
    FORBIDDEN_OPTIONS,
    FORBIDDEN_SUBCOMMANDS,
    STOP_GRACE_PERIOD,
    DriveScope,
    GoogleDriveCommandBuilder,
    RcloneAccountFiles,
    new_backup_dir,
    restore_interrupted,
    transfers_using,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    LEFT_RUNNING,
    SIGN_IN_EXPIRED,
)
from tests.unit.infrastructure.google_drive.test_provider import NOW, RCLONE, Harness

FILES = RcloneAccountFiles(
    config_file=Path("/cfg/work/rclone.conf"), cache_dir=Path("/cache/work")
)
OK = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)


class TestDownloadCommand:
    def build(self, local: Path, backup: Path) -> tuple[str, ...]:
        builder = GoogleDriveCommandBuilder(RCLONE)
        spec = builder.download(FILES, PurePosixPath("/Work Files"), local, backup)
        return spec.arguments

    def test_exact_arguments(self) -> None:
        arguments = self.build(Path("/home/u/My Drive:2"), Path("/data/b/run"))
        assert arguments[-5:] == (
            "copy",
            "gdrive:/Work Files",
            "/home/u/My Drive:2",
            "--backup-dir",
            "/data/b/run",
        )
        assert arguments[:4] == (
            "--config",
            "/cfg/work/rclone.conf",
            "--cache-dir",
            "/cache/work",
        )

    def test_never_destructive(self) -> None:
        arguments = set(self.build(Path("/home/u/Drive"), Path("/data/b/run")))
        assert not arguments & FORBIDDEN_SUBCOMMANDS
        assert not arguments & FORBIDDEN_OPTIONS

    @pytest.mark.parametrize(
        ("local", "backup"),
        [
            (Path("Drive"), Path("/data/b")),
            (Path("/home/u/Drive"), Path("b")),
            (Path("/home/u/Drive"), Path("/home/u/Drive/.backups")),
            (Path("/home/u/Drive"), Path("/home/u")),
        ],
    )
    def test_unsafe_paths_are_refused(self, local: Path, backup: Path) -> None:
        with pytest.raises(ValueError, match=r"absolute|overlaps"):
            self.build(local, backup)

    def test_remote_path_cannot_climb(self) -> None:
        with pytest.raises(ValueError):
            GoogleDriveCommandBuilder(RCLONE).download(
                FILES, PurePosixPath("/a/../.."), Path("/l"), Path("/b")
            )


class TestBackupFolders:
    def test_named_after_the_start_and_private(self, tmp_path: Path) -> None:
        root = tmp_path / "backups"
        at = datetime(2026, 11, 27, 9, 30, 5, tzinfo=UTC)
        folder = new_backup_dir(root, AccountId("work"), at)

        local_name = at.astimezone().strftime("%Y-%m-%d_%H-%M-%S")
        assert folder == root / "work" / local_name
        assert not folder.exists()  # rclone creates it only when needed
        assert stat.S_IMODE((root / "work").stat().st_mode) == 0o700
        assert stat.S_IMODE(root.stat().st_mode) == 0o700

    def test_a_taken_name_gets_a_number(self, tmp_path: Path) -> None:
        first = new_backup_dir(tmp_path, AccountId("work"), NOW)
        first.mkdir()
        second = new_backup_dir(tmp_path, AccountId("work"), NOW)
        assert second.name == f"{first.name}_2"


class TestRestoreInterrupted:
    def test_moves_back_only_what_is_missing(self, tmp_path: Path) -> None:
        backup, local = tmp_path / "backup", tmp_path / "local"
        (backup / "sub").mkdir(parents=True)
        (backup / "gone.txt").write_text("old version")
        (backup / "sub" / "deep.txt").write_text("old deep")
        (backup / "replaced.txt").write_text("old replaced")
        local.mkdir()
        (local / "replaced.txt").write_text("new version")

        restored = restore_interrupted(backup, local)

        assert sorted(restored) == [local / "gone.txt", local / "sub" / "deep.txt"]
        assert (local / "gone.txt").read_text() == "old version"
        assert (local / "sub" / "deep.txt").read_text() == "old deep"
        assert (local / "replaced.txt").read_text() == "new version"
        # The replaced file's old version is still kept as a backup.
        assert (backup / "replaced.txt").read_text() == "old replaced"
        assert not (backup / "sub").exists()

    def test_empty_backup_folder_is_removed(self, tmp_path: Path) -> None:
        backup, local = tmp_path / "backup", tmp_path / "local"
        backup.mkdir()
        (backup / "a.txt").write_text("a")
        local.mkdir()
        restore_interrupted(backup, local)
        assert not backup.exists()

    def test_no_backup_folder(self, tmp_path: Path) -> None:
        assert restore_interrupted(tmp_path / "none", tmp_path) == []


class TestTransfersUsing:
    CONFIG = Path("/cfg/work/rclone.conf")

    def test_finds_transfers_with_the_account_config(self) -> None:
        processes = [
            RunningProcess(
                1,
                Path("/usr/bin/rclone"),
                ("rclone", "--config", "/cfg/work/rclone.conf", "copy", "a", "b"),
            ),
            RunningProcess(
                2, None, ("/opt/rclone", "--config=/cfg/work/rclone.conf", "bisync")
            ),
            RunningProcess(
                3,
                Path("/usr/bin/rclone"),
                ("rclone", "--config", "/cfg/work/rclone.conf", "about", "gdrive:"),
            ),
            RunningProcess(
                4,
                Path("/usr/bin/rclone"),
                ("rclone", "--config", "/cfg/other/rclone.conf", "copy"),
            ),
            RunningProcess(
                5,
                Path("/usr/bin/python3"),
                ("python3", "rclone", "--config", "/cfg/work/rclone.conf", "copy"),
            ),
            RunningProcess(6, Path("/usr/bin/rclone"), ("rclone", "copy", "a", "b")),
        ]
        assert [p.pid for p in transfers_using(self.CONFIG, processes)] == [1, 2]


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def signed_in_downloader(harness: Harness) -> CloudAccount:
    account = harness.account(SyncDirection.DOWNLOAD_ONLY)
    harness.sign_in(account, DriveScope.READ_ONLY)
    (harness.root / "GoogleDrive").mkdir()
    return account


class TestProviderDownload:
    def test_runs_rclone_copy_into_the_local_folder(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)

        arguments = harness.runner.last.spec.arguments
        backup = Path(arguments[-1])
        assert arguments[-5:-1] == (
            "copy",
            "gdrive:/",
            str(harness.root / "GoogleDrive"),
            "--backup-dir",
        )
        assert backup.parent == harness.backup_root / "work"
        assert harness.provider.get_status(account).state is SyncState.SYNCING

    def test_success_stops_with_the_time_of_the_run(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(OK)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.STOPPED
        assert status.last_sync_at == NOW
        assert [change.state for change in harness.changes] == [
            SyncState.STARTING,
            SyncState.SYNCING,
            SyncState.STOPPED,
        ]

    def test_start_sync_runs_once_too(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.start_sync(account)
        assert harness.runner.last.spec.arguments[-5] == "copy"

    def test_a_running_download_is_not_started_twice(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        harness.provider.sync_now(account)
        assert len(harness.runner.runs) == 1

    def test_can_run_again_after_the_end(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(OK)
        harness.provider.sync_now(account)
        assert len(harness.runner.runs) == 2  # the lock was released

    def test_two_way_is_never_run_as_a_download(self, harness: Harness) -> None:
        account = harness.account(SyncDirection.BIDIRECTIONAL)
        harness.sign_in(account)
        (harness.root / "GoogleDrive").mkdir()
        harness.provider.sync_now(account)
        assert harness.provider.get_status(account).reconciliation_required
        assert harness.runner.runs == []

    def test_private_folders_are_refused(self, harness: Harness) -> None:
        account = harness.account(SyncDirection.DOWNLOAD_ONLY)
        harness.sign_in(account, DriveScope.READ_ONLY)
        harness.protected.mkdir()
        (harness.root / "GoogleDrive").symlink_to(harness.protected)

        harness.provider.sync_now(account)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert "private settings" in (status.error_message or "")
        assert harness.runner.runs == []

    def test_a_leftover_rclone_transfer_is_asked_to_stop(
        self, harness: Harness
    ) -> None:
        account = signed_in_downloader(harness)
        config = harness.store.config_file(account.id)
        harness.processes.append(
            RunningProcess(
                4242,
                Path("/usr/bin/rclone"),
                ("rclone", "--config", str(config), "copy", "gdrive:/", "/x"),
            )
        )
        harness.provider.sync_now(account)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert status.error_message == LEFT_RUNNING.format(pid=4242)
        assert harness.stopped == [4242]
        assert harness.runner.runs == []

        harness.processes.clear()  # it ended on SIGTERM
        harness.provider.sync_now(account)
        assert len(harness.runner.runs) == 1

    def test_every_leftover_transfer_is_asked_to_stop(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        config = str(harness.store.config_file(account.id))
        harness.processes.extend(
            [
                RunningProcess(
                    11, Path("/usr/bin/rclone"), ("rclone", "--config", config, "copy")
                ),
                RunningProcess(
                    12, Path("/usr/bin/rclone"), ("rclone", "--config", config, "sync")
                ),
                # Not this account's, and not a transfer: left alone.
                RunningProcess(
                    13,
                    Path("/usr/bin/rclone"),
                    (
                        "rclone",
                        "--config",
                        "/home/u/.config/rclone/rclone.conf",
                        "sync",
                    ),
                ),
                RunningProcess(
                    14, Path("/usr/bin/rclone"), ("rclone", "--config", config, "about")
                ),
            ]
        )
        harness.provider.sync_now(account)
        assert harness.stopped == [11, 12]

    def test_a_living_window_s_rclone_is_not_stopped(self, tmp_path: Path) -> None:
        first, second = Harness(tmp_path), Harness(tmp_path)
        account = signed_in_downloader(first)
        first.provider.sync_now(account)  # holds the account's lock
        second.processes.append(
            RunningProcess(
                31,
                Path("/usr/bin/rclone"),
                (
                    "rclone",
                    "--config",
                    str(second.store.config_file(account.id)),
                    "copy",
                ),
            )
        )
        second.provider.sync_now(account)
        assert second.stopped == []

    def test_unreadable_proc_does_not_block(self, harness: Harness) -> None:
        def broken() -> list[RunningProcess]:
            raise OSError("no /proc")

        harness.provider._find_processes = broken
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        assert len(harness.runner.runs) == 1

    def test_a_second_window_is_refused(self, tmp_path: Path) -> None:
        first, second = Harness(tmp_path), Harness(tmp_path)
        account = signed_in_downloader(first)
        first.provider.sync_now(account)
        second.provider.sync_now(account)

        message = second.provider.get_status(account).error_message or ""
        assert "another CloudSync GUI window" in message
        assert second.runner.runs == []

    def test_stop_asks_rclone_and_ends_stopped(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        harness.provider.stop_sync(account)

        run = harness.runner.last
        assert run.handle.stop_requests == [STOP_GRACE_PERIOD]
        assert harness.provider.get_status(account).state is SyncState.STOPPING
        run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))

        status = harness.provider.get_status(account)
        assert status.state is SyncState.STOPPED
        assert status.last_sync_at is None  # an unfinished run does not count

    def test_stop_without_a_run_does_nothing(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.stop_sync(account)
        assert harness.changes == []

    def test_a_stopped_run_puts_moved_files_back(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        run = harness.runner.last
        # What rclone does before a replacement arrives: old version moved away.
        backup = Path(run.spec.arguments[-1])
        backup.mkdir()
        (backup / "report.odt").write_text("my local edit")

        harness.provider.stop_sync(account)
        run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))

        local = harness.root / "GoogleDrive" / "report.odt"
        assert local.read_text() == "my local edit"
        assert not backup.exists()

    def test_a_successful_run_keeps_its_backups(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        backup = Path(harness.runner.last.spec.arguments[-1])
        backup.mkdir()
        (backup / "report.odt").write_text("my local edit")
        (harness.root / "GoogleDrive" / "report.odt").write_text("online version")

        harness.runner.last.finish(OK)

        assert (backup / "report.odt").read_text() == "my local edit"

    def test_missing_remote_folder_is_explained(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL,
                exit_code=3,
                error_output=("NOTICE: Failed to copy: directory not found",),
            )
        )
        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert status.error_message == (
            "The Google Drive folder / does not exist. "
            "NOTICE: Failed to copy: directory not found"
        )

    def test_unknown_exit_code(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=2)
        )
        assert harness.provider.get_status(account).error_message == (
            "The download failed (rclone exit code 2)."
        )

    def test_expired_sign_in_seen_in_the_output(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        run = harness.runner.last
        run.emit("ERROR : couldn't fetch token: invalid_grant", OutputStream.STDERR)
        for number in range(30):  # pushes the line out of the result's tail
            run.emit(f"ERROR : file {number}: failed", OutputStream.STDERR)
        run.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL,
                exit_code=7,
                error_output=("ERROR : file 29: failed",),
            )
        )
        status = harness.provider.get_status(account)
        assert status.error_message == SIGN_IN_EXPIRED
        assert status.sign_in_required

    def test_rclone_that_cannot_start(self, harness: Harness) -> None:
        account = signed_in_downloader(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.FAILED_TO_START)
        )
        assert harness.provider.get_status(account).error_message == (
            "rclone could not be started."
        )
