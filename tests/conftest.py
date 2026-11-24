"""Shared fixtures."""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SyncTarget,
)


@pytest.fixture
def sync_target() -> SyncTarget:
    return SyncTarget(
        local_path=Path("/home/user/OneDrive"),
        remote_path=PurePosixPath("/"),
    )


@pytest.fixture
def onedrive_account(sync_target: SyncTarget) -> CloudAccount:
    return CloudAccount(
        id=AccountId("onedrive-personal"),
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=sync_target,
    )


@pytest.fixture
def google_account(sync_target: SyncTarget) -> CloudAccount:
    return CloudAccount(
        id=AccountId("google-work"),
        display_name="Work",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=sync_target,
    )
