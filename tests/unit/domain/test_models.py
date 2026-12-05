"""Validation rules of the core domain models."""

import dataclasses
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainError, DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncDirection,
    SyncTarget,
    supports_conflict_policy,
)


class TestSyncTarget:
    def test_defaults_to_bidirectional(self, sync_target: SyncTarget) -> None:
        assert sync_target.direction is SyncDirection.BIDIRECTIONAL

    def test_rejects_relative_local_path(self) -> None:
        with pytest.raises(DomainValidationError, match="Local path"):
            SyncTarget(local_path=Path("OneDrive"), remote_path=PurePosixPath("/"))

    def test_rejects_relative_remote_path(self) -> None:
        with pytest.raises(DomainValidationError, match="Remote path"):
            SyncTarget(local_path=Path("/home/u"), remote_path=PurePosixPath("Docs"))

    def test_is_immutable(self, sync_target: SyncTarget) -> None:
        with pytest.raises(dataclasses.FrozenInstanceError):
            sync_target.direction = SyncDirection.UPLOAD_ONLY  # type: ignore[misc]


class TestCloudAccount:
    @pytest.mark.parametrize(
        "account_id",
        ["", "   ", "../evil", "a/b", "a b", ".", "..", "x\n", "\u00e9"],
    )
    def test_rejects_unsafe_id(self, account_id: str, sync_target: SyncTarget) -> None:
        # The id names folders that are deleted together with the account.
        with pytest.raises(DomainValidationError, match="id"):
            CloudAccount(
                id=AccountId(account_id),
                display_name="Personal",
                provider=ProviderType.ONEDRIVE,
                sync_target=sync_target,
            )

    @pytest.mark.parametrize("name", ["", "   "])
    def test_rejects_blank_display_name(
        self, name: str, sync_target: SyncTarget
    ) -> None:
        with pytest.raises(DomainValidationError, match="display name"):
            CloudAccount(
                id=AccountId("a1"),
                display_name=name,
                provider=ProviderType.ONEDRIVE,
                sync_target=sync_target,
            )

    def test_accounts_with_same_data_are_equal(
        self, onedrive_account: CloudAccount
    ) -> None:
        assert dataclasses.replace(onedrive_account) == onedrive_account


def test_validation_error_is_a_domain_error_and_a_value_error() -> None:
    assert issubclass(DomainValidationError, DomainError)
    assert issubclass(DomainValidationError, ValueError)


@pytest.mark.parametrize(
    ("member", "value"),
    [
        (ProviderType.ONEDRIVE, "onedrive"),
        (ProviderType.GOOGLE_DRIVE, "google_drive"),
        (SyncDirection.BIDIRECTIONAL, "bidirectional"),
        (SyncDirection.DOWNLOAD_ONLY, "download_only"),
        (SyncDirection.UPLOAD_ONLY, "upload_only"),
    ],
)
def test_stored_enum_values_never_change(
    member: ProviderType | SyncDirection, value: str
) -> None:
    assert member.value == value


def test_a_recorded_mount_point_must_be_absolute() -> None:
    with pytest.raises(DomainValidationError, match="Mount point"):
        SyncTarget(
            local_path=Path("/home/u/Drive"),
            remote_path=PurePosixPath("/"),
            mount_point=Path("relative"),
        )


class TestSyncTargetChoices:
    def test_export_format_must_be_a_known_one(self) -> None:
        with pytest.raises(DomainValidationError, match="export format"):
            SyncTarget(
                local_path=Path("/home/u"),
                remote_path=PurePosixPath("/"),
                google_export_format="docx",  # type: ignore[arg-type]
            )

    def test_conflict_policy_must_be_a_known_one(self) -> None:
        with pytest.raises(DomainValidationError, match="conflict policy"):
            SyncTarget(
                local_path=Path("/home/u"),
                remote_path=PurePosixPath("/"),
                conflict_policy="newer",  # type: ignore[arg-type]
            )


@pytest.mark.parametrize(
    ("installed", "supported", "usable"),
    [(True, True, True), (True, False, False), (False, True, False)],
)
def test_an_engine_is_usable_only_installed_and_supported(
    installed: bool, supported: bool, usable: bool
) -> None:
    engine = EngineInfo(name="rclone", installed=installed, supported=supported)
    assert engine.usable is usable


def test_only_google_drive_can_be_told_how_to_settle_conflicts() -> None:
    """rclone bisync has --conflict-resolve; the OneDrive client has no choice."""
    assert {p for p in ProviderType if supports_conflict_policy(p)} == {
        ProviderType.GOOGLE_DRIVE
    }
