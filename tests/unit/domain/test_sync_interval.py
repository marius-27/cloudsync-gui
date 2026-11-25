"""How often an account checks the cloud, and its limits."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.application.accounts import IntervalChange, InvalidIntervalError
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    DEFAULT_SYNC_INTERVAL,
    MAXIMUM_SYNC_INTERVAL,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncTarget,
    minimum_sync_interval,
)
from cloudsync_gui.infrastructure.persistence import (
    AccountStorageError,
    TomlAccountRepository,
)
from cloudsync_gui.infrastructure.providers.onedrive import OneDriveConfig, parse_config


def test_default_is_five_minutes(onedrive_account: CloudAccount) -> None:
    assert DEFAULT_SYNC_INTERVAL == 300
    assert onedrive_account.sync_target.interval_seconds == DEFAULT_SYNC_INTERVAL


def test_onedrive_minimum_matches_the_client() -> None:
    # Anything shorter is silently replaced by 300 by onedrive v2.5.12.
    assert minimum_sync_interval(ProviderType.ONEDRIVE) == 300


@pytest.mark.parametrize("seconds", [0, -5, MAXIMUM_SYNC_INTERVAL + 1])
def test_target_rejects_impossible_intervals(seconds: int) -> None:
    with pytest.raises(DomainValidationError):
        SyncTarget(
            local_path=Path("/home/u/x"),
            remote_path=PurePosixPath("/"),
            interval_seconds=seconds,
        )


@pytest.mark.parametrize("value", [True, 300.0, "300"])
def test_target_rejects_non_integers(value: object) -> None:
    with pytest.raises(DomainValidationError):
        SyncTarget(
            local_path=Path("/home/u/x"),
            remote_path=PurePosixPath("/"),
            interval_seconds=value,  # type: ignore[arg-type]
        )


def test_account_rejects_less_than_its_service_allows(
    onedrive_account: CloudAccount,
) -> None:
    with pytest.raises(DomainValidationError, match="at least 5 minutes"):
        replace(
            onedrive_account,
            sync_target=replace(onedrive_account.sync_target, interval_seconds=299),
        )


@pytest.fixture
def profile(onedrive_account: CloudAccount) -> AccountProfile:
    return AccountProfile(
        account=onedrive_account, created_at=datetime(2026, 11, 25, tzinfo=UTC)
    )


def test_with_interval(profile: AccountProfile) -> None:
    changed = profile.with_interval(3600)
    assert changed.account.sync_target.interval_seconds == 3600
    assert changed.id == profile.id
    assert profile.account.sync_target.interval_seconds == DEFAULT_SYNC_INTERVAL


def test_interval_survives_a_restart(tmp_path: Path, profile: AccountProfile) -> None:
    path = tmp_path / "accounts.toml"
    TomlAccountRepository(path).save(profile.with_interval(1800))
    (loaded,) = TomlAccountRepository(path).list_all()
    assert loaded.account.sync_target.interval_seconds == 1800


def test_files_from_before_the_interval_get_the_default(tmp_path: Path) -> None:
    path = tmp_path / "accounts.toml"
    path.write_text(
        'version = 1\n\n[[accounts]]\nid = "onedrive-old"\ndisplay_name = "Old"\n'
        'provider = "onedrive"\nlocal_path = "/home/u/OneDrive"\nremote_path = "/"\n'
        'direction = "bidirectional"\ncreated_at = 2026-11-25T12:00:00Z\n'
    )
    (loaded,) = TomlAccountRepository(path).list_all()
    assert loaded.account.sync_target.interval_seconds == DEFAULT_SYNC_INTERVAL


@pytest.mark.parametrize("value", ['"300"', "60", "true"])
def test_invalid_stored_interval_is_reported(tmp_path: Path, value: str) -> None:
    path = tmp_path / "accounts.toml"
    path.write_text(
        'version = 1\n\n[[accounts]]\nid = "onedrive-old"\ndisplay_name = "Old"\n'
        'provider = "onedrive"\nlocal_path = "/home/u/OneDrive"\nremote_path = "/"\n'
        f'direction = "bidirectional"\nsync_interval = {value}\n'
        "created_at = 2026-11-25T12:00:00Z\n"
    )
    with pytest.raises(AccountStorageError, match="Invalid account"):
        TomlAccountRepository(path).list_all()


def test_onedrive_monitor_interval_comes_from_the_account(
    profile: AccountProfile,
) -> None:
    config = OneDriveConfig.for_account(profile.with_interval(900).account)
    assert parse_config(config.render())["monitor_interval"] == "900"


def test_change_saves_the_new_interval(tmp_path: Path, profile: AccountProfile) -> None:
    repository = TomlAccountRepository(tmp_path / "accounts.toml")
    repository.save(profile)
    updated = IntervalChange(repository=repository).change(profile, 600)
    assert TomlAccountRepository(repository.path).get(profile.id) == updated


def test_change_refuses_too_short(tmp_path: Path, profile: AccountProfile) -> None:
    repository = TomlAccountRepository(tmp_path / "accounts.toml")
    repository.save(profile)
    with pytest.raises(InvalidIntervalError, match="at least 5 minutes"):
        IntervalChange(repository=repository).change(profile, 120)
    assert repository.get(profile.id) == profile
