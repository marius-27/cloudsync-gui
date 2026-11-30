"""Changing an account's deletion limit, saved for the next start."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from cloudsync_gui.application.accounts import (
    DeletionLimitChange,
    InvalidDeletionLimitError,
)
from cloudsync_gui.domain.models import AccountProfile, CloudAccount
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    OneDriveConfig,
    parse_config,
)


@pytest.fixture
def repository(tmp_path: Path) -> TomlAccountRepository:
    return TomlAccountRepository(tmp_path / "accounts.toml")


def saved(repository: TomlAccountRepository, account: CloudAccount) -> AccountProfile:
    profile = AccountProfile(account=account, created_at=datetime.now(UTC))
    repository.save(profile)
    return profile


def test_the_new_limit_survives_a_restart(
    repository: TomlAccountRepository, google_account: CloudAccount
) -> None:
    profile = saved(repository, google_account)
    updated = DeletionLimitChange(repository=repository).change(profile, 20)
    reloaded = TomlAccountRepository(repository.path).get(profile.id)
    assert reloaded == updated
    assert reloaded is not None and reloaded.account.deletion_limit == 20


def test_an_impossible_limit_is_refused_and_nothing_saved(
    repository: TomlAccountRepository, google_account: CloudAccount
) -> None:
    profile = saved(repository, google_account)
    with pytest.raises(InvalidDeletionLimitError, match="1 to 100"):
        DeletionLimitChange(repository=repository).change(profile, 150)
    assert repository.get(profile.id) == profile


def test_accounts_without_a_limit_keep_none_in_the_file(
    repository: TomlAccountRepository, onedrive_account: CloudAccount
) -> None:
    saved(repository, onedrive_account)
    assert "deletion_limit" not in repository.path.read_text()


def test_the_onedrive_client_gets_the_accounts_limit(
    onedrive_account: CloudAccount,
) -> None:
    default = parse_config(OneDriveConfig.for_account(onedrive_account).render())
    assert default["classify_as_big_delete"] == "100"  # D21, not the client's 1000
    profile = AccountProfile(account=onedrive_account, created_at=datetime.now(UTC))
    own = OneDriveConfig.for_account(profile.with_deletion_limit(2500).account)
    assert parse_config(own.render())["classify_as_big_delete"] == "2500"
