"""Deletion limits per service (FR-07, D21)."""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SyncTarget,
    default_deletion_limit,
    deletion_limit_range,
)


def account(provider: ProviderType, limit: object = None) -> CloudAccount:
    return CloudAccount(
        id=AccountId("a"),
        display_name="A",
        provider=provider,
        sync_target=SyncTarget(
            local_path=Path("/home/u/A"),
            remote_path=PurePosixPath("/"),
            deletion_limit=limit,  # type: ignore[arg-type]
        ),
    )


def test_the_defaults_chosen_for_each_service() -> None:
    assert default_deletion_limit(ProviderType.ONEDRIVE) == 100
    assert default_deletion_limit(ProviderType.GOOGLE_DRIVE) == 50
    assert deletion_limit_range(ProviderType.ONEDRIVE) == (1, 100_000)
    assert deletion_limit_range(ProviderType.GOOGLE_DRIVE) == (1, 100)


def test_an_account_without_its_own_limit_uses_the_default() -> None:
    assert account(ProviderType.ONEDRIVE).deletion_limit == 100
    assert account(ProviderType.GOOGLE_DRIVE).deletion_limit == 50
    assert account(ProviderType.GOOGLE_DRIVE, 20).deletion_limit == 20


@pytest.mark.parametrize(
    ("provider", "limit"),
    [
        (ProviderType.GOOGLE_DRIVE, 0),
        (ProviderType.GOOGLE_DRIVE, 101),
        (ProviderType.ONEDRIVE, 0),
        (ProviderType.ONEDRIVE, 100_001),
        (ProviderType.ONEDRIVE, True),
        (ProviderType.ONEDRIVE, "100"),
    ],
)
def test_limits_outside_the_engines_range_are_refused(
    provider: ProviderType, limit: object
) -> None:
    with pytest.raises(DomainValidationError, match="deletion limit"):
        account(provider, limit)


def test_the_edges_are_accepted() -> None:
    assert account(ProviderType.GOOGLE_DRIVE, 100).deletion_limit == 100
    assert account(ProviderType.ONEDRIVE, 1).deletion_limit == 1
