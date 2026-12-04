"""OneDriveProvider driven by a fake process runner: no process is started."""

from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfigStore,
    OneDriveEvent,
    OneDriveProvider,
    classify_line,
)
from cloudsync_gui.infrastructure.providers.onedrive.instances import (
    OneDriveInstance,
)
from tests.fakes import FakeProcessRunner, FakeScheduler
from tests.onedrive_database import create_client_database

EXECUTABLE = Path("/usr/bin/onedrive")
INSTALLED = ClientDetection(
    info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
    executable=EXECUTABLE,
)
START = datetime(2026, 11, 25, 10, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("line", "event"),
    [
        ("Sync with Microsoft OneDrive is complete", OneDriveEvent.SYNC_COMPLETED),
        ("Starting a sync with Microsoft OneDrive", OneDriveEvent.SYNC_STARTED),
        ("Syncing changes from Microsoft OneDrive ...", OneDriveEvent.SYNC_STARTED),
        (
            "Performing initial synchronisation to ensure consistent local state ...",
            OneDriveEvent.SYNC_STARTED,
        ),
        ("[10:00] Starting a sync with Microsoft OneDrive", OneDriveEvent.SYNC_STARTED),
        ("Uploading new file: notes.txt ... done", OneDriveEvent.ACTIVITY),
        ("Remaining free space on OneDrive: 5 GiB", None),
    ],
)
def test_classify_line(line: str, event: OneDriveEvent | None) -> None:
    assert classify_line(line) is event


class Harness:
    """A provider wired to fakes, with helpers to drive it."""

    def __init__(self, root: Path, detection: ClientDetection = INSTALLED) -> None:
        self.runner = FakeProcessRunner()
        self.scheduler = FakeScheduler()
        self.store = OneDriveConfigStore(root / "config")
        self.changes: list[SyncStatus] = []
        self.stopped: list[int] = []
        """Processes the provider asked to stop (never real ones)."""
        times: Iterator[datetime] = (START + timedelta(minutes=i) for i in range(100))
        self.provider = OneDriveProvider(
            self.runner,
            self.store,
            detect=lambda: detection,
            clock=lambda: next(times),
            on_status_changed=self.changes.append,
            protected_folders=(root / "private",),
            schedule=self.scheduler,
            find_instances=lambda: self.instances,
            terminate=self.stopped.append,
        )
        self.instances: list[OneDriveInstance] = []
        self.account = CloudAccount(
            id=AccountId("personal"),
            display_name="Personal",
            provider=ProviderType.ONEDRIVE,
            sync_target=SyncTarget(
                local_path=root / "OneDrive", remote_path=PurePosixPath("/")
            ),
        )

    def sign_in(self, *, first_two_way_done: bool = True) -> None:
        """Signed in; by default also past the confirmed first two-way run,
        which only the tests about that first run start without."""
        directory = self.store.config_dir(self.account.id)
        directory.mkdir(parents=True, exist_ok=True)
        (directory / TOKEN_FILE_NAME).write_text("token")
        if first_two_way_done:
            # That run left the client's database behind.
            create_client_database(directory)
            self.store.mark_two_way_ready(
                self.account.id, self.account.sync_target.local_path
            )

    # Methods rather than properties: mypy would otherwise remember the value
    # checked by one assert and call the next, different, check unreachable.
    def state(self) -> SyncState:
        return self.provider.get_status(self.account).state

    def status(self) -> SyncStatus:
        return self.provider.get_status(self.account)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.sign_in()
    return harness


class TestStart:
    def test_starts_monitor_with_own_confdir(self, harness: Harness) -> None:
        harness.provider.start_sync(harness.account)

        assert harness.state() is SyncState.STARTING
        confdir = harness.store.config_dir(harness.account.id)
        assert list(harness.runner.last.spec.arguments) == [
            "--confdir",
            str(confdir),
            "--monitor",
            "--verbose",
            "--disable-notifications",
        ]
        assert (confdir / "config").exists()

    def test_start_while_active_does_nothing(self, harness: Harness) -> None:
        harness.provider.start_sync(harness.account)
        harness.provider.start_sync(harness.account)
        assert len(harness.runner.runs) == 1

    def test_not_signed_in_never_starts_the_client(self, tmp_path: Path) -> None:
        harness = Harness(tmp_path)
        harness.provider.start_sync(harness.account)

        assert harness.runner.runs == []
        assert harness.state() is SyncState.ERROR
        assert harness.status().error_message == "This account is not signed in yet."

    @pytest.mark.parametrize(
        "detection",
        [
            ClientDetection(
                info=EngineInfo(name="onedrive", installed=False), executable=None
            ),
            ClientDetection(
                info=EngineInfo(
                    name="onedrive", installed=True, version="v2.4.25", supported=False
                ),
                executable=EXECUTABLE,
            ),
        ],
    )
    def test_unusable_client_is_an_error(
        self, tmp_path: Path, detection: ClientDetection
    ) -> None:
        harness = Harness(tmp_path, detection)
        harness.sign_in()
        harness.provider.start_sync(harness.account)

        assert harness.runner.runs == []
        assert harness.state() is SyncState.ERROR

    def test_changed_folder_after_sync_requires_confirmed_resync(
        self, harness: Harness, tmp_path: Path
    ) -> None:
        confdir = harness.store.config_dir(harness.account.id)
        (confdir / "config").write_text(f'sync_dir = "{tmp_path / "Old"}"\n')
        (confdir / "items.sqlite3").touch()

        harness.provider.start_sync(harness.account)

        assert harness.runner.runs == []
        assert harness.state() is SyncState.ERROR
        assert "resync" in (harness.status().error_message or "")


class TestProgress:
    def test_follows_client_messages(self, harness: Harness) -> None:
        harness.provider.start_sync(harness.account)
        run = harness.runner.last

        run.emit("Performing initial synchronisation to ensure consistent local state")
        assert harness.state() is SyncState.SYNCING
        run.emit("Downloading file: Documents/report.docx ... done")
        assert harness.state() is SyncState.SYNCING
        run.emit("Sync with Microsoft OneDrive is complete")
        assert harness.state() is SyncState.IDLE
        assert harness.status().last_sync_at == START

        run.emit("Starting a sync with Microsoft OneDrive")
        run.emit("Sync with Microsoft OneDrive is complete")
        assert harness.status().last_sync_at == START + timedelta(minutes=1)

    def test_completion_without_start_message_still_counts(
        self, harness: Harness
    ) -> None:
        harness.provider.start_sync(harness.account)
        harness.runner.last.emit("Sync with Microsoft OneDrive is complete")
        assert harness.state() is SyncState.IDLE

    def test_listener_hears_each_real_change_once(self, harness: Harness) -> None:
        harness.provider.start_sync(harness.account)
        run = harness.runner.last
        run.emit("Starting a sync with Microsoft OneDrive")
        run.emit("Syncing changes from Microsoft OneDrive ...")  # already syncing
        run.emit("Sync with Microsoft OneDrive is complete")

        assert [change.state for change in harness.changes] == [
            SyncState.STARTING,
            SyncState.SYNCING,
            SyncState.IDLE,
        ]


class TestStopAndExit:
    def test_stop_then_process_end(self, harness: Harness) -> None:
        harness.provider.start_sync(harness.account)
        run = harness.runner.last
        run.emit("Sync with Microsoft OneDrive is complete")

        harness.provider.stop_sync(harness.account)
        assert harness.state() is SyncState.STOPPING
        assert run.handle.stop_requests != []

        run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
        assert harness.state() is SyncState.STOPPED
        assert harness.status().last_sync_at == START

    def test_stop_without_process_does_nothing(self, harness: Harness) -> None:
        harness.provider.stop_sync(harness.account)
        assert harness.state() is SyncState.STOPPED

    def test_client_error_is_explained(self, harness: Harness) -> None:
        harness.provider.sync_now(harness.account)
        run = harness.runner.last
        run.emit("ERROR: The local file system returned an error", OutputStream.STDERR)
        run.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL,
                exit_code=1,
                error_output=("ERROR: The local file system returned an error",),
            )
        )

        assert harness.state() is SyncState.ERROR
        assert harness.status().error_message == (
            "The OneDrive client exited with code 1. "
            "ERROR: The local file system returned an error"
        )
        assert not harness.status().restart_pending  # a single run is not kept up

    @pytest.mark.parametrize(
        ("exit_status", "reason"),
        [
            (ExitStatus.CRASHED, "stopped unexpectedly"),
            (ExitStatus.FAILED_TO_START, "could not be started"),
        ],
    )
    def test_abnormal_end_is_an_error(
        self, harness: Harness, exit_status: ExitStatus, reason: str
    ) -> None:
        harness.provider.start_sync(harness.account)
        harness.runner.last.finish(ProcessResult(exit_status=exit_status))
        assert harness.state() is SyncState.ERROR
        assert reason in (harness.status().error_message or "")

    def test_can_restart_after_error(self, harness: Harness) -> None:
        harness.provider.start_sync(harness.account)
        harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.CRASHED))
        harness.provider.start_sync(harness.account)

        assert harness.state() is SyncState.STARTING
        assert harness.status().error_message is None
        assert len(harness.runner.runs) == 2


def test_engine_detection_is_cached_until_refreshed(tmp_path: Path) -> None:
    calls: list[int] = []

    def detect() -> ClientDetection:
        calls.append(1)
        return INSTALLED

    provider = OneDriveProvider(
        FakeProcessRunner(), OneDriveConfigStore(tmp_path), detect=detect
    )
    provider.check_engine()
    provider.check_engine()
    assert len(calls) == 1
    provider.refresh_engine()
    assert len(calls) == 2


@pytest.mark.parametrize("folder", ["private", "private/notes", "."])
def test_folder_with_private_data_is_never_synced(
    harness: Harness, tmp_path: Path, folder: str
) -> None:
    (tmp_path / "private").mkdir()
    harness.account = replace(
        harness.account,
        sync_target=replace(
            harness.account.sync_target, local_path=(tmp_path / folder).absolute()
        ),
    )
    harness.provider.start_sync(harness.account)
    assert harness.state() is SyncState.ERROR
    assert "private" in (harness.status().error_message or "")
    assert harness.runner.runs == []
