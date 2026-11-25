"""The "change synchronization direction" use case."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from cloudsync_gui.application.accounts import (
    AccountStillSyncingError,
    DirectionChange,
    DirectionChangeNotConfirmedError,
)
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    SyncDirection,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.providers.onedrive import (
    OneDriveConfig,
    OneDriveConfigStore,
    parse_config,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import DATABASE_FILE_NAME


@pytest.fixture
def profile(onedrive_account: CloudAccount) -> AccountProfile:
    return AccountProfile(
        account=onedrive_account, created_at=datetime(2026, 11, 25, tzinfo=UTC)
    )


def use_case(
    tmp_path: Path, profile: AccountProfile, state: SyncState = SyncState.STOPPED
) -> tuple[DirectionChange, TomlAccountRepository]:
    repository = TomlAccountRepository(tmp_path / "accounts.toml")
    repository.save(profile)
    message = "x" if state is SyncState.ERROR else None
    change = DirectionChange(
        repository=repository,
        status_of=lambda account: SyncStatus(
            account_id=account.id, state=state, error_message=message
        ),
    )
    return change, repository


def test_safe_change_is_saved_without_confirmation(
    tmp_path: Path, profile: AccountProfile
) -> None:
    change, repository = use_case(tmp_path, profile)
    updated = change.change(profile, SyncDirection.DOWNLOAD_ONLY)
    assert updated.account.sync_target.direction is SyncDirection.DOWNLOAD_ONLY
    reloaded = TomlAccountRepository(repository.path).get(profile.id)
    assert reloaded == updated


def test_dangerous_change_needs_confirmation(
    tmp_path: Path, profile: AccountProfile
) -> None:
    downloading = profile.with_direction(SyncDirection.DOWNLOAD_ONLY)
    change, repository = use_case(tmp_path, downloading)
    with pytest.raises(DirectionChangeNotConfirmedError):
        change.change(downloading, SyncDirection.BIDIRECTIONAL)
    assert repository.get(profile.id) == downloading

    updated = change.change(downloading, SyncDirection.BIDIRECTIONAL, confirmed=True)
    assert repository.get(profile.id) == updated


@pytest.mark.parametrize("state", [SyncState.IDLE, SyncState.SYNCING])
def test_running_account_is_left_alone(
    tmp_path: Path, profile: AccountProfile, state: SyncState
) -> None:
    change, repository = use_case(tmp_path, profile, state)
    with pytest.raises(AccountStillSyncingError, match="Stop synchronizing"):
        change.change(profile, SyncDirection.DOWNLOAD_ONLY, confirmed=True)
    assert repository.get(profile.id) == profile


def test_onedrive_gets_the_new_direction_without_a_resync(
    tmp_path: Path, profile: AccountProfile
) -> None:
    store = OneDriveConfigStore(tmp_path / "config")
    first = store.write(profile.id, OneDriveConfig.for_account(profile.account))
    (first.config_dir / DATABASE_FILE_NAME).write_text("synced before")

    upload_only = profile.with_direction(SyncDirection.UPLOAD_ONLY)
    written = store.write(profile.id, OneDriveConfig.for_account(upload_only.account))

    # The client (v2.5.12) only asks for --resync when sync_dir, skip_* and
    # similar options change; the direction is not one of them.
    assert not written.resync_required
    values = parse_config((written.config_dir / "config").read_text())
    assert values["upload_only"] == "true"
    assert values["no_remote_delete"] == "true"
    assert "download_only" not in values
