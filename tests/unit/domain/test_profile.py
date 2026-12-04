"""AccountProfile and account ids."""

import re
from collections.abc import Callable
from dataclasses import FrozenInstanceError
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ConflictPolicy,
    GoogleExportFormat,
    ProviderType,
    SelectiveSync,
    SyncTarget,
    new_account_id,
)
from cloudsync_gui.domain.models.profile import MAX_DISPLAY_NAME_LENGTH

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def make_account(
    name: str = "Personal", account_id: str = "onedrive-0123456789ab"
) -> CloudAccount:
    return CloudAccount(
        id=AccountId(account_id),
        display_name=name,
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(
            local_path=Path("/home/u/OneDrive"), remote_path=PurePosixPath("/")
        ),
    )


@pytest.mark.parametrize("provider", list(ProviderType))
def test_new_ids_are_safe_for_folders_and_name_the_service(
    provider: ProviderType,
) -> None:
    account_id = new_account_id(provider)
    assert re.fullmatch(rf"{provider.value}-[0-9a-f]{{12}}", account_id)


def test_new_ids_are_unique() -> None:
    ids = {new_account_id(ProviderType.ONEDRIVE) for _ in range(1000)}
    assert len(ids) == 1000


def test_profile_exposes_its_account() -> None:
    profile = AccountProfile(account=make_account(), created_at=NOW)
    assert profile.id == "onedrive-0123456789ab"
    assert profile.provider is ProviderType.ONEDRIVE
    assert profile.display_name == "Personal"
    assert profile.remote_identity is None
    assert profile.start_automatically is False  # D16: only when asked for


def test_created_at_must_have_a_time_zone() -> None:
    with pytest.raises(DomainValidationError):
        AccountProfile(account=make_account(), created_at=datetime(2026, 11, 25))
    AccountProfile(
        account=make_account(),
        created_at=datetime(2026, 11, 25, tzinfo=timezone(timedelta(hours=2))),
    )


def test_display_name_length_limit() -> None:
    AccountProfile(account=make_account("x" * MAX_DISPLAY_NAME_LENGTH), created_at=NOW)
    with pytest.raises(DomainValidationError):
        AccountProfile(
            account=make_account("x" * (MAX_DISPLAY_NAME_LENGTH + 1)), created_at=NOW
        )


def test_blank_identity_is_rejected() -> None:
    with pytest.raises(DomainValidationError):
        AccountProfile(account=make_account(), created_at=NOW, remote_identity=" ")


def test_renaming_keeps_the_id_and_folders() -> None:
    profile = AccountProfile(account=make_account(), created_at=NOW)
    renamed = profile.renamed("  Work  ")
    assert renamed.display_name == "Work"
    assert renamed.id == profile.id
    assert renamed.account.sync_target == profile.account.sync_target
    assert renamed.created_at == profile.created_at
    assert profile.display_name == "Personal"


@pytest.mark.parametrize("name", ["", "   ", "x" * (MAX_DISPLAY_NAME_LENGTH + 1)])
def test_renaming_is_validated(name: str) -> None:
    profile = AccountProfile(account=make_account(), created_at=NOW)
    with pytest.raises(DomainValidationError):
        profile.renamed(name)


def test_signed_in_as() -> None:
    profile = AccountProfile(account=make_account(), created_at=NOW)
    signed_in = profile.signed_in_as(" ana@example.com ")
    assert signed_in.remote_identity == "ana@example.com"
    assert signed_in.id == profile.id
    with pytest.raises(DomainValidationError):
        profile.signed_in_as("  ")


def test_profiles_are_immutable() -> None:
    profile = AccountProfile(account=make_account(), created_at=NOW)
    with pytest.raises(FrozenInstanceError):
        profile.start_automatically = False  # type: ignore[misc]


def profile() -> AccountProfile:
    return AccountProfile(account=make_account(), created_at=NOW)


@pytest.mark.parametrize(
    ("change", "field", "value"),
    [
        (lambda p: p.with_deletion_limit(25), "deletion_limit", 25),
        (
            lambda p: p.with_selection(SelectiveSync.only(["Work"])),
            "selection",
            SelectiveSync.only(["Work"]),
        ),
        (
            lambda p: p.with_google_export_format(GoogleExportFormat.LINKS),
            "google_export_format",
            GoogleExportFormat.LINKS,
        ),
        (
            lambda p: p.with_conflict_policy(ConflictPolicy.LOCAL),
            "conflict_policy",
            ConflictPolicy.LOCAL,
        ),
    ],
    ids=["deletion limit", "selection", "export format", "conflict policy"],
)
def test_a_setting_changes_only_itself(
    change: Callable[[AccountProfile], AccountProfile], field: str, value: object
) -> None:
    before = profile()
    after = change(before)
    assert getattr(after.account.sync_target, field) == value
    assert getattr(before.account.sync_target, field) != value  # a new profile
    assert after.id == before.id
    assert after.created_at == before.created_at
    assert after.account.display_name == before.account.display_name
    for other in ("local_path", "remote_path", "direction"):
        assert getattr(after.account.sync_target, other) == getattr(
            before.account.sync_target, other
        )


def test_a_changed_setting_is_still_validated() -> None:
    with pytest.raises(DomainValidationError):
        profile().with_deletion_limit(-1)
