"""A manual synchronization with real processes and a simulated client."""

import sys
import time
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
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import (
    OutputLine,
    ProcessResult,
    ProcessSpec,
    QtProcessRunner,
)
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfigStore,
    OneDriveProvider,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import RESYNC_REQUIRED
from tests.integration.test_qt_process_runner import wait_until
from tests.onedrive_database import create_client_database

SIMULATED_CLIENT = f"""#!{sys.executable}
import sys
arguments = sys.argv[1:]
assert "--sync" in arguments and "--monitor" not in arguments
mode = open(arguments[arguments.index("--confdir") + 1] + "/mode").read()
if mode == "resync":
    print("An application configuration change has been detected where a "
          "--resync is required", file=sys.stderr)
    # Like the client, it would ask before going on; stdin must not block.
    answer = sys.stdin.readline()
    sys.exit(1)
print("Starting a sync with Microsoft OneDrive", flush=True)
print("Downloading file: Documents/report.docx ... done", flush=True)
print("Sync with Microsoft OneDrive is complete", flush=True)
"""


@pytest.fixture
def setup(
    qapp: QCoreApplication, tmp_path: Path
) -> tuple[SyncService, CloudAccount, OneDriveConfigStore, list[SyncStatus]]:
    client = tmp_path / "onedrive"
    client.write_text(SIMULATED_CLIENT)
    client.chmod(0o755)
    store = OneDriveConfigStore(tmp_path / "config")
    changes: list[SyncStatus] = []
    detection = ClientDetection(
        info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
        executable=client,
    )
    factory = ProviderFactory()
    factory.register(
        ProviderType.ONEDRIVE,
        lambda: OneDriveProvider(
            QtProcessRunner(),
            store,
            detect=lambda: detection,
            on_status_changed=changes.append,
            protected_folders=(),
        ),
    )
    account = CloudAccount(
        id=AccountId("onedrive-manual"),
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
    return SyncService(factory.get), account, store, changes


def test_manual_sync_runs_once_and_stops(
    setup: tuple[SyncService, CloudAccount, OneDriveConfigStore, list[SyncStatus]],
) -> None:
    service, account, store, changes = setup
    (store.config_dir(account.id) / "mode").write_text("ok")
    service.sync_now(account)
    wait_until(lambda: service.status(account).state is SyncState.STOPPED)
    assert service.status(account).last_sync_at is not None
    assert [c.state for c in changes] == [
        SyncState.STARTING,
        SyncState.SYNCING,
        SyncState.IDLE,
        SyncState.STOPPED,
    ]


def test_resync_request_does_not_hang_and_is_explained(
    setup: tuple[SyncService, CloudAccount, OneDriveConfigStore, list[SyncStatus]],
) -> None:
    service, account, store, _ = setup
    (store.config_dir(account.id) / "mode").write_text("resync")
    service.sync_now(account)
    wait_until(lambda: service.status(account).state is SyncState.ERROR)
    assert service.status(account).error_message == RESYNC_REQUIRED


def test_engines_never_wait_for_keyboard_input(qapp: QCoreApplication) -> None:
    lines: list[OutputLine] = []
    results: list[ProcessResult] = []
    started = time.monotonic()
    QtProcessRunner().start(
        ProcessSpec(
            program=Path(sys.executable),
            arguments=(
                "-c",
                "import sys; print(repr(sys.stdin.read()))",
            ),
        ),
        on_output=lines.append,
        on_finished=results.append,
    )
    wait_until(lambda: bool(results))
    assert time.monotonic() - started < 5
    assert lines[-1].text == "''"
