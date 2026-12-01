"""Per-account conflict policies (FR-08, D33), from setting to engine option."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.application.accounts.conflict_policy_change import (
    ConflictPolicyChange,
)
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    DEFAULT_CONFLICT_POLICY,
    AccountId,
    AccountProfile,
    CloudAccount,
    ConflictPolicy,
    ProviderType,
    supports_conflict_policy,
)
from cloudsync_gui.infrastructure.persistence import (
    AccountStorageError,
    TomlAccountRepository,
)
from cloudsync_gui.presentation.views import MainWindow
from tests.unit.infrastructure.google_drive.test_provider import Harness
from tests.unit.infrastructure.google_drive.test_two_way import reconciled


def profile(
    account: CloudAccount, policy: ConflictPolicy | None = None
) -> AccountProfile:
    created = AccountProfile(
        account=account, created_at=datetime(2026, 12, 1, tzinfo=UTC)
    )
    return created if policy is None else created.with_conflict_policy(policy)


def test_only_google_drive_has_a_choice() -> None:
    assert supports_conflict_policy(ProviderType.GOOGLE_DRIVE)
    assert not supports_conflict_policy(ProviderType.ONEDRIVE)
    assert DEFAULT_CONFLICT_POLICY is ConflictPolicy.ASK


def test_an_invalid_policy_is_refused(google_account: CloudAccount) -> None:
    with pytest.raises(DomainValidationError):
        replace(google_account.sync_target, conflict_policy="newer")  # type: ignore[arg-type]


class TestSaved:
    def test_round_trip(self, tmp_path: Path, google_account: CloudAccount) -> None:
        file = tmp_path / "accounts.toml"
        TomlAccountRepository(file).save(profile(google_account, ConflictPolicy.LOCAL))
        assert 'conflict_policy = "local"' in file.read_text()
        loaded = TomlAccountRepository(file).get(google_account.id)
        assert loaded is not None
        assert loaded.account.sync_target.conflict_policy is ConflictPolicy.LOCAL

    def test_the_default_is_not_written(
        self, tmp_path: Path, google_account: CloudAccount
    ) -> None:
        file = tmp_path / "accounts.toml"
        TomlAccountRepository(file).save(profile(google_account))
        assert "conflict_policy" not in file.read_text()
        loaded = TomlAccountRepository(file).get(google_account.id)
        assert loaded is not None
        assert loaded.account.sync_target.conflict_policy is ConflictPolicy.ASK

    def test_an_unknown_value_is_an_error(
        self, tmp_path: Path, google_account: CloudAccount
    ) -> None:
        file = tmp_path / "accounts.toml"
        TomlAccountRepository(file).save(profile(google_account, ConflictPolicy.LOCAL))
        file.write_text(file.read_text().replace('"local"', '"coin-toss"'))
        with pytest.raises(AccountStorageError):
            TomlAccountRepository(file).list_all()


@pytest.mark.parametrize(
    ("policy", "option"),
    [
        (ConflictPolicy.ASK, "none"),
        (ConflictPolicy.NEWER, "newer"),
        (ConflictPolicy.LOCAL, "path1"),
        (ConflictPolicy.ONLINE, "path2"),
    ],
)
def test_the_engine_is_told(
    tmp_path: Path, policy: ConflictPolicy, option: str
) -> None:
    harness = Harness(tmp_path)
    account = reconciled(harness)
    account = replace(
        account, sync_target=replace(account.sync_target, conflict_policy=policy)
    )
    harness.provider.sync_now(account)
    arguments = harness.runner.last.spec.arguments
    assert arguments[arguments.index("--conflict-resolve") + 1] == option
    # Whatever the winner, the other version is kept.
    assert arguments[arguments.index("--conflict-loser") + 1] == "num"


class Saved(AccountRepository):
    """Records what is saved; nothing else is used by the change."""

    def __init__(self) -> None:
        self.profiles: list[AccountProfile] = []
        self.backups: list[str] = []

    def list_all(self) -> list[AccountProfile]:
        return list(self.profiles)

    def get(self, account_id: AccountId) -> AccountProfile | None:
        return None

    def save(self, profile: AccountProfile) -> None:
        self.profiles.append(profile)

    def remove(self, account_id: AccountId) -> None:
        pass


def change(saved: Saved) -> ConflictPolicyChange:
    return ConflictPolicyChange(repository=saved, back_up=saved.backups.append)


class TestChange:
    def test_saved_after_a_backup(self, google_account: CloudAccount) -> None:
        saved = Saved()
        updated = change(saved).change(profile(google_account), ConflictPolicy.NEWER)
        assert updated.account.sync_target.conflict_policy is ConflictPolicy.NEWER
        assert saved.profiles == [updated]
        assert len(saved.backups) == 1

    def test_the_same_policy_changes_nothing(
        self, google_account: CloudAccount
    ) -> None:
        saved = Saved()
        change(saved).change(profile(google_account), ConflictPolicy.ASK)
        assert saved.profiles == [] and saved.backups == []

    def test_onedrive_is_refused(self, onedrive_account: CloudAccount) -> None:
        with pytest.raises(ValueError, match="decides conflicts itself"):
            change(Saved()).change(profile(onedrive_account), ConflictPolicy.LOCAL)


class TestMenu:
    def test_google_drive_choice(
        self, qtbot: QtBot, google_account: CloudAccount
    ) -> None:
        owner = profile(google_account)
        window = MainWindow(list_accounts=lambda: [owner])
        qtbot.addWidget(window)
        with (
            patch.object(
                QInputDialog,
                "getItem",
                return_value=("This computer's version wins", True),
            ) as asked,
            qtbot.waitSignal(window.conflict_policy_change_requested) as blocker,
        ):
            window.conflict_policy_action.trigger()
        assert blocker.args == [owner, ConflictPolicy.LOCAL]
        assert asked.call_args.args[4] == 0  # the current policy, Ask me

    def test_onedrive_explains_instead(
        self, qtbot: QtBot, onedrive_account: CloudAccount
    ) -> None:
        window = MainWindow(list_accounts=lambda: [profile(onedrive_account)])
        qtbot.addWidget(window)
        emitted: list[object] = []
        window.conflict_policy_change_requested.connect(lambda *a: emitted.append(a))
        with (
            patch.object(QMessageBox, "information") as told,
            patch.object(QInputDialog, "getItem") as asked,
        ):
            window.conflict_policy_action.trigger()
        assert "safeBackup" in told.call_args.args[2]
        asked.assert_not_called()
        assert emitted == []
