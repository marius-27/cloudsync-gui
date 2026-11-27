"""Google Drive downloads with the real rclone engine, but no Google account.

A small wrapper stands in for the rclone executable: it swaps the account's
configuration for one whose ``gdrive`` remote is a local folder, then runs
the real rclone with every other argument unchanged. The copy, the backups
and the reaction to being stopped are therefore rclone's own.
"""

import shutil
import sys
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.google_drive import (
    DriveScope,
    DriveSettings,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
)
from tests.integration.test_qt_process_runner import wait_until

REAL_RCLONE = shutil.which("rclone")

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")

WRAPPER = """#!{python}
import os, sys
arguments = sys.argv[1:]
index = arguments.index("--config")
arguments[index + 1] = {local_config!r}
extra = {extra_file!r}
if os.path.exists(extra):
    arguments += open(extra).read().split()
os.execv({rclone!r}, [{rclone!r}, *arguments])
"""


class Setup:
    def __init__(
        self,
        tmp_path: Path,
        direction: SyncDirection = SyncDirection.DOWNLOAD_ONLY,
    ) -> None:
        assert REAL_RCLONE is not None
        self.remote = tmp_path / "online"
        self.local = tmp_path / "GoogleDrive"
        self.backups = tmp_path / "data" / "backups"
        self.extra = tmp_path / "extra-arguments"
        local_config = tmp_path / "local-remote.conf"
        local_config.write_text("[gdrive]\ntype = local\n")
        self.rclone = tmp_path / "rclone"
        self.rclone.write_text(
            WRAPPER.format(
                python=sys.executable,
                local_config=str(local_config),
                extra_file=str(self.extra),
                rclone=REAL_RCLONE,
            )
        )
        self.rclone.chmod(0o755)

        self.store = RcloneConfigStore(
            tmp_path / "config", tmp_path / "state", tmp_path / "cache"
        )
        self.provider = GoogleDriveProvider(
            QtProcessRunner(),
            self.store,
            detect=lambda: RcloneDetection(
                info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
                executable=self.rclone,
            ),
            backup_root=self.backups,
            protected_folders=[tmp_path / "protected"],
            find_processes=list,
        )
        self.account = CloudAccount(
            id=AccountId("work"),
            display_name="Work",
            provider=ProviderType.GOOGLE_DRIVE,
            sync_target=SyncTarget(
                local_path=self.local,
                # The local remote reads this absolute path.
                remote_path=PurePosixPath(self.remote.as_posix()),
                direction=direction,
            ),
        )
        scope = (
            DriveScope.READ_ONLY
            if direction is SyncDirection.DOWNLOAD_ONLY
            else DriveScope.FULL
        )
        config = self.store.write(self.account.id, DriveSettings(scope=scope))
        config.write_text(
            config.read_text().rstrip()
            + '\ntoken = {"access_token":"x","refresh_token":"1//r"}\n'
        )

    def run(self) -> None:
        self.provider.sync_now(self.account)
        wait_until(lambda: not self.status().is_active, timeout_ms=20_000)

    def status(self) -> SyncStatus:
        return self.provider.get_status(self.account)

    def backed_up(self) -> dict[str, str]:
        return {
            path.name: path.read_text()
            for path in self.backups.rglob("*")
            if path.is_file()
        }


def test_download_keeps_every_local_version(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = Setup(tmp_path)
    (setup.remote / "sub").mkdir(parents=True)
    (setup.remote / "report.txt").write_text("online version")
    (setup.remote / "sub" / "new.txt").write_text("new online")
    setup.local.mkdir()
    (setup.local / "report.txt").write_text("my local edit")
    (setup.local / "only-here.txt").write_text("never uploaded, never deleted")

    setup.run()

    status = setup.status()
    assert status.state is SyncState.STOPPED, status.error_message
    assert status.last_sync_at is not None
    assert (setup.local / "report.txt").read_text() == "online version"
    assert (setup.local / "sub" / "new.txt").read_text() == "new online"
    assert (setup.local / "only-here.txt").exists()
    assert setup.backed_up() == {"report.txt": "my local edit"}
    # Nothing was written online.
    assert sorted(p.name for p in setup.remote.rglob("*")) == [
        "new.txt",
        "report.txt",
        "sub",
    ]

    # A file deleted online stays on the computer.
    (setup.remote / "sub" / "new.txt").unlink()
    setup.run()
    assert (setup.local / "sub" / "new.txt").read_text() == "new online"


def test_missing_online_folder(qapp: QCoreApplication, tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.extra.write_text("--retries 1")
    setup.run()
    status = setup.status()
    assert status.state is SyncState.ERROR
    assert (status.error_message or "").startswith(
        f"The Google Drive folder {setup.remote} does not exist."
    )


def test_stopping_mid_transfer_puts_the_local_file_back(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = Setup(tmp_path)
    setup.remote.mkdir()
    (setup.remote / "big.bin").write_bytes(b"x" * (8 * 1024 * 1024))
    setup.local.mkdir()
    (setup.local / "big.bin").write_text("my local version")
    setup.extra.write_text("--bwlimit 512k")  # slow enough to stop half-way

    setup.provider.sync_now(setup.account)
    # rclone moves the local version away before the new one is complete.
    wait_until(lambda: "big.bin" in setup.backed_up(), timeout_ms=20_000)
    setup.provider.stop_sync(setup.account)
    wait_until(lambda: not setup.status().is_active, timeout_ms=20_000)

    assert setup.status().state is SyncState.STOPPED
    assert setup.status().last_sync_at is None
    assert (setup.local / "big.bin").read_text() == "my local version"
    assert setup.backed_up() == {}
    assert not any(setup.local.glob("*.partial"))
