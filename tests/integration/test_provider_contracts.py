"""Both providers keep the same CloudProvider contract, with simulated engines.

Real processes, the real configuration stores and each engine's own words:
the lines printed in each situation are those of the OneDrive client
v2.5.12 and rclone v1.76.0, as their providers recognise them. Runs here
download only, the one direction every service starts with and that needs
no first comparison.
"""

from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncDirection,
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
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfig,
    OneDriveConfigStore,
    OneDriveProvider,
)
from tests.contracts.cloud_provider import (
    CloudProviderContract,
    World,
    simulated_engine,
)

ONEDRIVE_LINES = {
    "ok": [
        "Starting a sync with Microsoft OneDrive",
        "Sync with Microsoft OneDrive is complete",
    ],
    "slow": ["Starting a sync with Microsoft OneDrive"],
    "fail": ["ERROR: An unexpected error occurred while processing the request"],
    "auth": [
        "ERROR: You will need to issue a --reauth and re-authorise this client "
        "to obtain a fresh auth token."
    ],
    "offline": [
        "Unable to reach the Microsoft OneDrive API service at this point in "
        "time, re-trying network tests based on applicable intervals"
    ],
}

RCLONE_LINES = {
    "ok": ["INFO  : There was nothing to transfer"],
    "fail": [
        "ERROR : Attempt 1/1 failed with 1 errors and: unexpected end of JSON input"
    ],
    "auth": [
        "ERROR : : error reading source root directory: couldn't fetch token: "
        "invalid_grant: maybe token was revoked?"
    ],
    "offline": [
        'ERROR : Attempt 1/1 failed with 1 errors and: Get "https://www.googleapis'
        '.com/drive/v3/files": dial tcp: lookup www.googleapis.com: no such host'
    ],
}


def download_only(root: Path, provider: ProviderType) -> CloudAccount:
    folder = root / provider.value
    folder.mkdir()
    return CloudAccount(
        id=AccountId(f"{provider.value}-contract"),
        display_name="Contract",
        provider=provider,
        sync_target=SyncTarget(
            local_path=folder,
            remote_path=PurePosixPath("/"),
            direction=SyncDirection.DOWNLOAD_ONLY,
        ),
    )


class TestOneDriveProvider(CloudProviderContract):
    @pytest.fixture
    def world(self, qapp: QCoreApplication, tmp_path: Path) -> Iterator[World]:
        state = tmp_path / "engine"
        client = simulated_engine(
            tmp_path / "bin" / "onedrive",
            state,
            runs=["--sync", "--monitor"],
            continuous=["--monitor"],
            lines=ONEDRIVE_LINES,
        )
        store = OneDriveConfigStore(tmp_path / "config")
        account = download_only(tmp_path, ProviderType.ONEDRIVE)
        store.write(account.id, OneDriveConfig.for_account(account))
        (store.config_dir(account.id) / TOKEN_FILE_NAME).write_text("token")
        runner = QtProcessRunner()

        def provider(info: EngineInfo) -> OneDriveProvider:
            detection = ClientDetection(
                info=info, executable=client if info.installed else None
            )
            return OneDriveProvider(
                runner,
                store,
                detect=lambda: detection,
                protected_folders=[tmp_path / "config"],
            )

        world = World(
            provider=provider(
                EngineInfo(name="onedrive", installed=True, version="v2.5.12")
            ),
            provider_type=ProviderType.ONEDRIVE,
            engine_name="onedrive",
            account=account,
            state=state,
            found=provider,
        )
        yield world
        world.provider.stop_sync(account)
        runner.shutdown(grace_period=2)


class TestGoogleDriveProvider(CloudProviderContract):
    @pytest.fixture
    def world(self, qapp: QCoreApplication, tmp_path: Path) -> Iterator[World]:
        state = tmp_path / "engine"
        rclone = simulated_engine(
            tmp_path / "bin" / "rclone",
            state,
            runs=["copy", "sync", "bisync"],
            continuous=[],
            lines=RCLONE_LINES,
            stream="stderr",
        )
        store = RcloneConfigStore(
            tmp_path / "config", tmp_path / "state", tmp_path / "cache"
        )
        account = download_only(tmp_path, ProviderType.GOOGLE_DRIVE)
        config = store.write(account.id, DriveSettings(scope=DriveScope.READ_ONLY))
        config.write_text(
            config.read_text().rstrip() + '\ntoken = {"access_token": "x", '
            '"refresh_token": "1//contract"}\n'
        )
        runner = QtProcessRunner()

        def provider(info: EngineInfo) -> GoogleDriveProvider:
            detection = RcloneDetection(
                info=info, executable=rclone if info.installed else None
            )
            return GoogleDriveProvider(
                runner,
                store,
                detect=lambda: detection,
                backup_root=tmp_path / "backups",
                protected_folders=[tmp_path / "config", tmp_path / "state"],
            )

        world = World(
            provider=provider(
                EngineInfo(name="rclone", installed=True, version="v1.76.0")
            ),
            provider_type=ProviderType.GOOGLE_DRIVE,
            engine_name="rclone",
            account=account,
            state=state,
            found=provider,
        )
        yield world
        world.provider.stop_sync(account)
        runner.shutdown(grace_period=2)
