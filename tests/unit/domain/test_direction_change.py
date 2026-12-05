"""What changing a synchronization direction implies."""

from datetime import UTC, datetime

import pytest

from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    ProviderType,
    RiskLevel,
    SyncDirection,
    direction_change_risks,
    needs_confirmation,
)

TWO_WAY = SyncDirection.BIDIRECTIONAL
DOWN = SyncDirection.DOWNLOAD_ONLY
UP = SyncDirection.UPLOAD_ONLY


@pytest.mark.parametrize(
    ("old", "new", "dangerous", "words"),
    [
        (TWO_WAY, DOWN, False, ["no longer be uploaded"]),
        (TWO_WAY, UP, False, ["no longer be downloaded"]),
        (DOWN, TWO_WAY, True, ["while the account was download-only"]),
        (UP, TWO_WAY, True, ["while the account was upload-only"]),
        (
            DOWN,
            UP,
            True,
            ["no longer be downloaded", "while the account was download-only"],
        ),
        (
            UP,
            DOWN,
            True,
            ["no longer be uploaded", "while the account was upload-only"],
        ),
    ],
)
def test_every_change_is_described(
    old: SyncDirection, new: SyncDirection, dangerous: bool, words: list[str]
) -> None:
    risks = direction_change_risks(ProviderType.ONEDRIVE, old, new)
    text = " ".join(risk.message for risk in risks)
    for word in words:
        assert word in text
    assert needs_confirmation(risks) is dangerous


def test_no_change_has_no_consequence() -> None:
    assert direction_change_risks(ProviderType.ONEDRIVE, DOWN, DOWN) == []


@pytest.mark.parametrize(
    ("old", "new", "sign_in"),
    [(TWO_WAY, DOWN, True), (DOWN, UP, True), (TWO_WAY, UP, False)],
)
def test_google_changes_of_access_need_a_new_sign_in(
    old: SyncDirection, new: SyncDirection, sign_in: bool
) -> None:
    risks = direction_change_risks(ProviderType.GOOGLE_DRIVE, old, new)
    notices = [r for r in risks if "sign in to Google again" in r.message]
    assert bool(notices) is sign_in
    assert all(r.level is RiskLevel.NOTICE for r in notices)


def test_with_direction_keeps_everything_else(onedrive_account: CloudAccount) -> None:
    profile = AccountProfile(
        account=onedrive_account, created_at=datetime(2026, 11, 25, tzinfo=UTC)
    )
    changed = profile.with_direction(DOWN)
    assert changed.account.sync_target.direction is DOWN
    assert changed.id == profile.id
    assert changed.account.sync_target.local_path == (
        profile.account.sync_target.local_path
    )
    assert profile.account.sync_target.direction is TWO_WAY
