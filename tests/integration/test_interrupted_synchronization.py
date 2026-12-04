"""Synchronization interrupted in every way the system can, then resumed (D36).

Real processes throughout: OneDrive's client is a script that behaves like
v2.5.12, Google Drive's engine is the real rclone with a local folder playing
the part of Drive. Each test interrupts a run (the application ends abruptly
and leaves its engine running, the system kills the engine, or the
interruption damages the engine's state) and checks that the next run puts
things right by itself, or with the one confirmation it needs, and that
nothing is lost or uploaded half done.

An engine left running by an application that ended must look like the real
one to the process list (``/proc/<pid>/exe``), so it is a copy of the Python
interpreter named ``onedrive`` or ``rclone``.
"""

import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    RetryPolicy,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.processes.inspection import (
    ProcessLister,
    list_processes,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleDriveProvider,
    RcloneDetection,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    LEFT_RUNNING as RCLONE_LEFT_RUNNING,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfig,
    OneDriveConfigStore,
    OneDriveProvider,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import DATABASE_FILE_NAME
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    LEFT_RUNNING as CLIENT_LEFT_RUNNING,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    RECORD_DAMAGED_TWO_WAY,
)
from tests.integration.test_google_drive_download import Setup, pytestmark
from tests.integration.test_google_drive_recovery import rclone_working_on
from tests.integration.test_google_drive_two_way import reconciled
from tests.integration.test_qt_process_runner import wait_until
from tests.onedrive_database import create_client_database

__all__ = ["pytestmark"]  # skipped without rclone, like the Google tests

CLIENT = """#!{python}
import os, signal, sqlite3, sys, time
arguments = sys.argv[1:]
confdir = arguments[arguments.index("--confdir") + 1]
def note(text):
    open({events!r}, "a").write(text + "\\n")
def stop(signum, frame):
    note("stopped")
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
mode = open({mode!r}).read().strip() if os.path.exists({mode!r}) else "normal"
note(("monitor" if "--monitor" in arguments else "sync") + " " + mode)
if mode == "corrupt":
    print("The database file appears to be corrupt. This could be due to "
          "incomplete or failed writes, hardware issues, or unexpected "
          "interruptions during database operations.", flush=True)
    sys.exit(1)
# Like the client: its record of what it synchronized.
database = sqlite3.connect(os.path.join(confdir, "items.sqlite3"))
database.execute("CREATE TABLE IF NOT EXISTS item (driveId TEXT, id TEXT)")
database.close()
print("Starting a sync with Microsoft OneDrive", flush=True)
print("Sync with Microsoft OneDrive is complete", flush=True)
while "--monitor" in arguments:
    time.sleep(0.05)
"""

LEFT_BEHIND = """
import os, signal, sys, time
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
open(os.environ["READY_FILE"], "w").close()
time.sleep(60)
"""
"""An engine that keeps running after the application ended, until asked."""

QUICK_RESTARTS = RetryPolicy(first_delay=1, max_delay=1)


def leave_engine_running(
    tmp_path: Path, name: str, *arguments: str
) -> subprocess.Popen[bytes]:
    """An engine called ``name`` left running by an application that ended.

    It is a copy of the interpreter, so the process list shows ``name`` as
    the program, as for the real engine; ``PYTHONHOME`` lets the copy find
    its standard library.
    """
    engine = tmp_path / "left-behind" / name
    engine.parent.mkdir(exist_ok=True)
    shutil.copy(os.path.realpath(sys.executable), engine)
    ready = engine.parent / f"{name}.ready"
    process = subprocess.Popen(
        [str(engine), "-c", LEFT_BEHIND, *arguments],
        env=dict(os.environ, PYTHONHOME=sys.base_prefix, READY_FILE=str(ready)),
        start_new_session=True,  # no longer the application's child group
    )
    # Once it handles SIGTERM, as the engine does from its start.
    wait_until(ready.exists, timeout_ms=5_000)
    assert _is_running_as(process.pid, name)
    return process


def _is_running_as(pid: int, name: str) -> bool:
    try:
        return Path(os.readlink(f"/proc/{pid}/exe")).name == name
    except OSError:
        return False


def ended_when_asked(process: subprocess.Popen[bytes]) -> bool:
    """Whether it exited by itself after SIGTERM (code 0), not killed."""
    try:
        return process.wait(timeout=10) == 0
    finally:
        if process.poll() is None:
            process.kill()


# --- OneDrive ---------------------------------------------------------------------


class OneDrive:
    """A two-way OneDrive account past its first run, with a scripted client."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.events = root / "client-events.txt"
        self.mode = root / "client-mode"
        client = root / "onedrive-client"
        client.write_text(
            CLIENT.format(
                python=sys.executable, events=str(self.events), mode=str(self.mode)
            )
        )
        client.chmod(0o755)
        self.store = OneDriveConfigStore(root / "config")
        self.account = CloudAccount(
            id=AccountId("personal"),
            display_name="Personal",
            provider=ProviderType.ONEDRIVE,
            sync_target=SyncTarget(
                local_path=root / "OneDrive", remote_path=PurePosixPath("/")
            ),
        )
        self.store.write(self.account.id, OneDriveConfig.for_account(self.account))
        self.config_dir = self.store.config_dir(self.account.id)
        (self.config_dir / TOKEN_FILE_NAME).write_text("token")
        create_client_database(self.config_dir)
        self.store.mark_two_way_ready(
            self.account.id, self.account.sync_target.local_path
        )
        self.runner = QtProcessRunner()
        detection = ClientDetection(
            info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
            executable=client,
        )
        # Real process list and real SIGTERM: only processes of this test
        # use the account's own configuration directory.
        self.provider = OneDriveProvider(
            self.runner,
            self.store,
            detect=lambda: detection,
            restart_policy=QUICK_RESTARTS,
            protected_folders=[root / "protected"],
        )

    def status(self) -> SyncStatus:
        return self.provider.get_status(self.account)

    def client_events(self) -> list[str]:
        return self.events.read_text().splitlines() if self.events.exists() else []

    def client_pid(self) -> int:
        """The scripted client the provider started for the account."""
        for entry in Path("/proc").iterdir():
            if not entry.name.isdigit():
                continue
            try:
                arguments = (entry / "cmdline").read_bytes().split(b"\0")
            except OSError:
                continue
            if str(self.config_dir).encode() in arguments and any(
                argument.endswith(b"onedrive-client") for argument in arguments
            ):
                return int(entry.name)
        raise AssertionError("The client is not running")


@pytest.fixture
def onedrive(qapp: QCoreApplication, tmp_path: Path) -> Iterator[OneDrive]:
    world = OneDrive(tmp_path)
    yield world
    world.provider.stop_sync(world.account)
    world.runner.shutdown(grace_period=2)


def test_a_client_left_by_a_crashed_application_is_stopped_then_replaced(
    onedrive: OneDrive, tmp_path: Path
) -> None:
    left = leave_engine_running(
        tmp_path, "onedrive", "--confdir", str(onedrive.config_dir), "--monitor"
    )

    onedrive.provider.start_sync(onedrive.account)

    status = onedrive.status()
    assert status.error_message == (
        f"{CLIENT_LEFT_RUNNING.format(pid=left.pid)} It is started again automatically."
    )
    assert ended_when_asked(left)  # SIGTERM, so it could save its state
    # Started again by itself, now that the account is free.
    wait_until(lambda: onedrive.status().state is SyncState.IDLE, timeout_ms=10_000)
    assert onedrive.client_events() == ["monitor normal"]


def test_a_client_killed_by_the_system_is_started_again(onedrive: OneDrive) -> None:
    onedrive.provider.start_sync(onedrive.account)
    wait_until(lambda: onedrive.status().state is SyncState.IDLE, timeout_ms=10_000)

    os.kill(onedrive.client_pid(), signal.SIGKILL)  # out of memory, say

    wait_until(lambda: onedrive.status().restart_pending, timeout_ms=10_000)
    wait_until(lambda: onedrive.status().state is SyncState.IDLE, timeout_ms=10_000)
    assert onedrive.client_events() == ["monitor normal", "monitor normal"]
    assert not onedrive.status().restart_pending


def test_a_database_damaged_by_an_interruption_is_set_aside_and_rebuilt(
    onedrive: OneDrive,
) -> None:
    onedrive.mode.write_text("corrupt")
    onedrive.provider.start_sync(onedrive.account)
    wait_until(lambda: not onedrive.status().is_active, timeout_ms=10_000)

    status = onedrive.status()
    assert status.error_message == RECORD_DAMAGED_TWO_WAY.format(
        name=DATABASE_FILE_NAME
    )
    assert status.reconciliation_required  # nothing merged without the user
    damaged = onedrive.config_dir / f"{DATABASE_FILE_NAME}.damaged"
    assert damaged.exists()
    assert not (onedrive.config_dir / DATABASE_FILE_NAME).exists()

    # The user confirms the merge; the client builds a new record.
    onedrive.mode.write_text("normal")
    onedrive.provider.reconcile(onedrive.account)
    wait_until(lambda: not onedrive.status().is_active, timeout_ms=10_000)
    assert onedrive.status().state is SyncState.STOPPED
    onedrive.provider.start_sync(onedrive.account)
    wait_until(lambda: onedrive.status().state is SyncState.IDLE, timeout_ms=10_000)
    assert onedrive.client_events() == [
        "monitor corrupt",
        "sync normal",
        "monitor normal",
    ]
    assert damaged.exists()  # kept for whoever wants to look at it


# --- Google Drive -----------------------------------------------------------------


def restarted(
    setup: Setup, find_processes: ProcessLister = list_processes
) -> GoogleDriveProvider:
    """The provider of an application started again on the same settings,
    with the real process list unless told otherwise."""
    detection = RcloneDetection(
        info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
        executable=setup.rclone,
    )
    return GoogleDriveProvider(
        QtProcessRunner(),
        setup.store,
        detect=lambda: detection,
        backup_root=setup.backups,
        protected_folders=[setup.local.parent / "protected"],
        find_processes=find_processes,
    )


def run(provider: GoogleDriveProvider, account: CloudAccount) -> SyncStatus:
    provider.sync_now(account)
    wait_until(lambda: not provider.get_status(account).is_active, timeout_ms=30_000)
    return provider.get_status(account)


def test_a_two_way_run_killed_with_the_application_resumes_at_the_next_start(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = reconciled(tmp_path)
    big = b"x" * (8 * 1024 * 1024)
    (setup.remote / "big.bin").write_bytes(big)
    (setup.local / "plan.txt").write_text("second plan")
    setup.extra.write_text("--bwlimit 512k")

    setup.provider.sync_now(setup.account)
    wait_until(lambda: any(setup.local.glob("big.bin.*.partial")), timeout_ms=20_000)
    # The application and its engine end at once, mid-transfer.
    os.kill(rclone_working_on(setup.local), signal.SIGKILL)
    wait_until(lambda: not setup.status().is_active, timeout_ms=20_000)
    workdir = setup.store.workdir(setup.account.id)
    assert any(workdir.glob("*.lck")), "bisync left its lock"
    setup.extra.unlink()

    provider = restarted(setup, find_processes=list)
    status = run(provider, setup.account)

    assert status.state is SyncState.STOPPED, status.error_message
    assert not status.reconciliation_required  # resumed, nothing to confirm
    assert not any(workdir.glob("*.lck"))
    assert (setup.local / "big.bin").read_bytes() == big
    assert (setup.remote / "plan.txt").read_text() == "second plan"
    for side in (setup.local, setup.remote):
        assert not any(side.rglob("*.partial"))
    assert sorted(p.name for p in setup.local.iterdir()) == sorted(
        p.name for p in setup.remote.iterdir()
    )
    # And the run after that has nothing left to repair.
    assert run(provider, setup.account).state is SyncState.STOPPED


def test_rclone_left_by_a_crashed_application_is_stopped_then_the_run_works(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = reconciled(tmp_path)
    config_file = setup.store.config_file(setup.account.id)
    left = leave_engine_running(
        tmp_path, "rclone", "bisync", "--config", str(config_file)
    )
    (setup.local / "after-restart.txt").write_text("new")
    # Real process list and real SIGTERM, as after a real restart.
    provider = restarted(setup)

    status = run(provider, setup.account)

    assert status.state is SyncState.ERROR
    assert status.error_message == RCLONE_LEFT_RUNNING.format(pid=left.pid)
    assert not (setup.remote / "after-restart.txt").exists()  # not meanwhile
    assert ended_when_asked(left)

    status = run(provider, setup.account)
    assert status.state is SyncState.STOPPED, status.error_message
    assert (setup.remote / "after-restart.txt").read_text() == "new"
