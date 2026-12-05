"""OneDriveProvider with real processes, against a simulated OneDrive client.

The simulated client is a small script that prints the same progress
messages as the real one. The real client is never run, so these tests do
not need a Microsoft account and cannot touch anyone's files.
"""

import sys
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfigStore,
    OneDriveProvider,
)
from tests.integration.test_qt_process_runner import wait_until
from tests.onedrive_database import create_client_database

SIMULATED_CLIENT = f"""#!{sys.executable}
import sys, time
arguments = sys.argv[1:]
assert arguments[0] == "--confdir" and "--monitor" in arguments
for message in [
    "Monitor mode is active: Starting initial sync ...",
    "Performing initial synchronisation to ensure consistent local state ...",
    "Downloading file: Documents/Raport ă.docx ... done",
    "Sync with Microsoft OneDrive is complete",
]:
    print(message, flush=True)
time.sleep(60)
"""


@pytest.fixture
def service(
    qapp: QCoreApplication, tmp_path: Path
) -> Iterator[tuple[SyncService, CloudAccount]]:
    client = tmp_path / "onedrive"
    client.write_text(SIMULATED_CLIENT)
    client.chmod(0o755)

    runner = QtProcessRunner()
    store = OneDriveConfigStore(tmp_path / "config")
    detection = ClientDetection(
        info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
        executable=client,
    )
    factory = ProviderFactory()
    factory.register(
        ProviderType.ONEDRIVE,
        lambda: OneDriveProvider(runner, store, detect=lambda: detection),
    )

    account = CloudAccount(
        id=AccountId("personal"),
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

    yield SyncService(factory.get), account
    runner.shutdown(grace_period=1)


def test_full_cycle_through_sync_service(
    service: tuple[SyncService, CloudAccount],
) -> None:
    sync_service, account = service

    sync_service.start(account)
    wait_until(lambda: sync_service.status(account).state is SyncState.IDLE)
    assert sync_service.status(account).last_sync_at is not None

    sync_service.stop(account)
    wait_until(lambda: sync_service.status(account).state is SyncState.STOPPED)
    assert sync_service.status(account).last_sync_at is not None
