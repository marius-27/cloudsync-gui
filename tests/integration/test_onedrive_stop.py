"""Stopping with real processes: a client that exits cleanly, and one that
ignores the request and has to be killed."""

import sys
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfigStore,
    OneDriveProvider,
)
from tests.integration.test_qt_process_runner import wait_until
from tests.onedrive_database import create_client_database

CLEAN = f"""#!{sys.executable}
import signal, sys, time
def stop(*_):
    print("Aborting further file upload due to application exit request", flush=True)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
print("Sync with Microsoft OneDrive is complete", flush=True)
while True:
    time.sleep(0.05)
"""

STUBBORN = f"""#!{sys.executable}
import signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print("Sync with Microsoft OneDrive is complete", flush=True)
while True:
    time.sleep(0.05)
"""


@pytest.mark.parametrize(("script", "stubborn"), [(CLEAN, False), (STUBBORN, True)])
def test_stop_ends_in_stopped_either_way(
    qapp: QCoreApplication, tmp_path: Path, script: str, stubborn: bool
) -> None:
    client = tmp_path / "onedrive"
    client.write_text(script)
    client.chmod(0o755)
    store = OneDriveConfigStore(tmp_path / "config")
    runner = QtProcessRunner()
    provider = OneDriveProvider(
        runner,
        store,
        detect=lambda: ClientDetection(
            info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
            executable=client,
        ),
        protected_folders=(),
        stop_grace_period=0.5,
    )
    account = CloudAccount(
        id=AccountId("onedrive-stop"),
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
        wait_until(lambda: provider.get_status(account).state is SyncState.IDLE)
        provider.stop_sync(account)
        assert provider.get_status(account).state is SyncState.STOPPING
        wait_until(lambda: provider.get_status(account).state is SyncState.STOPPED)
        assert runner.running_count == 0
    finally:
        runner.shutdown(grace_period=0.5)
