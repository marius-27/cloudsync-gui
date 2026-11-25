"""GoogleDriveProvider with real processes, against a simulated rclone.

The simulated rclone checks the arguments it receives and prints what the
real ``rclone about --json`` prints. No Google account is needed and no
network is used.
"""

import sys
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.google_drive import (
    DriveSettings,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
    StorageResult,
)
from tests.integration.test_qt_process_runner import wait_until

SIMULATED_RCLONE = f"""#!{sys.executable}
import json, sys
arguments = sys.argv[1:]
assert arguments[0] == "--config" and "--ask-password=false" in arguments
assert arguments[-3:] == ["about", "gdrive:", "--json"]
usage = {{"total": 16106127360, "used": 5368709120, "free": 10737418240}}
print(json.dumps(usage, indent=2))
"""


def test_fetch_storage_through_real_process(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    rclone = tmp_path / "rclone"
    rclone.write_text(SIMULATED_RCLONE)
    rclone.chmod(0o755)

    store = RcloneConfigStore(
        tmp_path / "config", tmp_path / "state", tmp_path / "cache"
    )
    provider = GoogleDriveProvider(
        QtProcessRunner(),
        store,
        detect=lambda: RcloneDetection(
            info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
            executable=rclone,
        ),
    )
    account = CloudAccount(
        id=AccountId("work"),
        display_name="Work",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(
            local_path=tmp_path / "GoogleDrive", remote_path=PurePosixPath("/")
        ),
    )
    config = store.write(account.id, DriveSettings())
    config.write_text(config.read_text().rstrip() + '\ntoken = {"access_token":"x"}\n')

    results: list[StorageResult] = []
    provider.fetch_storage(account, results.append)
    wait_until(lambda: bool(results))

    assert len(results) == 1
    usage = results[0].usage
    assert usage is not None, results[0].error
    assert usage.total == 16106127360
    assert usage.used_fraction == 1 / 3
