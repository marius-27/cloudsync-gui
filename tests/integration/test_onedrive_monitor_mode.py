"""Continuous synchronization with real processes, a real Qt timer and a
simulated client in monitor mode."""

import sys
import time
from collections.abc import Callable
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfigStore,
    OneDriveProvider,
)
from cloudsync_gui.infrastructure.timers import Cancel, qt_schedule
from tests.integration.test_qt_process_runner import wait_until
from tests.onedrive_database import create_client_database

SIMULATED_CLIENT = f"""#!{sys.executable}
import sys, time
assert "--monitor" in sys.argv
print("Starting a sync with Microsoft OneDrive", flush=True)
print("Sync with Microsoft OneDrive is complete", flush=True)
time.sleep(0.5)
print("[M] Local file changed: Documents/report.docx", flush=True)
print("Uploading modified file: Documents/report.docx ... done", flush=True)
time.sleep(60)
"""


def fast(seconds: float, callback: Callable[[], None]) -> Cancel:
    """The real Qt timer, with the quiet period shortened for the test."""
    return qt_schedule(seconds / 50, callback)


def test_changes_between_cycles_end_up_to_date(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    client = tmp_path / "onedrive"
    client.write_text(SIMULATED_CLIENT)
    client.chmod(0o755)
    store = OneDriveConfigStore(tmp_path / "config")
    changes: list[SyncStatus] = []
    runner = QtProcessRunner()
    provider = OneDriveProvider(
        runner,
        store,
        detect=lambda: ClientDetection(
            info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
            executable=client,
        ),
        on_status_changed=changes.append,
        protected_folders=(),
        schedule=fast,
    )
    account = CloudAccount(
        id=AccountId("onedrive-monitor"),
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(
            local_path=tmp_path / "OneDrive", remote_path=PurePosixPath("/")
        ),
    )
    confdir = store.config_dir(account.id)
    confdir.mkdir(parents=True)
    (confdir / TOKEN_FILE_NAME).write_text("token")
    # Past the confirmed first two-way run (tested on its own elsewhere).
    create_client_database(store.config_dir(account.id))
    store.mark_two_way_ready(account.id, account.sync_target.local_path)

    try:
        provider.start_sync(account)
        wait_until(lambda: len([c for c in changes if c.state is SyncState.IDLE]) == 2)
        assert [c.state for c in changes] == [
            SyncState.STARTING,
            SyncState.SYNCING,
            SyncState.IDLE,
            SyncState.SYNCING,
            SyncState.IDLE,
        ]
        first, second = (c.last_sync_at for c in changes if c.state is SyncState.IDLE)
        assert first is not None and second is not None and second >= first
        assert provider.get_status(account).is_active
    finally:
        runner.shutdown(grace_period=1)


def test_qt_schedule_fires_once_and_can_be_cancelled(qapp: QCoreApplication) -> None:
    fired: list[str] = []
    qt_schedule(0.01, lambda: fired.append("kept"))
    cancel = qt_schedule(0.01, lambda: fired.append("cancelled"))
    cancel()
    wait_until(lambda: bool(fired))
    # Give the cancelled one well past its due time.
    later = time.monotonic() + 0.1
    wait_until(lambda: time.monotonic() > later)
    assert fired == ["kept"]
