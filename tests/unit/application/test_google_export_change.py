"""Changing Google document export preferences safely."""

from datetime import UTC, datetime

import pytest

from cloudsync_gui.application.accounts import AccountStillSyncingError
from cloudsync_gui.application.accounts.google_export_change import GoogleExportChange
from cloudsync_gui.application.errors import ConfigurationBackupError
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    GoogleExportFormat,
    SyncState,
    SyncStatus,
)
from tests.unit.application.test_settings_backups import LoggingRepository


def test_backup_precedes_saving(google_account: CloudAccount) -> None:
    profile = AccountProfile(account=google_account, created_at=datetime.now(UTC))
    log: list[str] = []
    repository = LoggingRepository(log, profile)
    use_case = GoogleExportChange(
        repository=repository,
        status_of=lambda account: SyncStatus(account_id=account.id),
        back_up=lambda reason: log.append(f"backup: {reason}"),
    )
    updated = use_case.change(profile, GoogleExportFormat.OPEN_DOCUMENT)
    assert repository.get(profile.id) == updated
    assert (
        updated.account.sync_target.google_export_format
        is GoogleExportFormat.OPEN_DOCUMENT
    )
    assert log[0].startswith("backup:") and log[1] == "save"


def test_active_account_is_not_changed(google_account: CloudAccount) -> None:
    profile = AccountProfile(account=google_account, created_at=datetime.now(UTC))
    log: list[str] = []
    use_case = GoogleExportChange(
        repository=LoggingRepository(log, profile),
        status_of=lambda account: SyncStatus(
            account_id=account.id, state=SyncState.SYNCING
        ),
    )
    with pytest.raises(AccountStillSyncingError):
        use_case.change(profile, GoogleExportFormat.LINKS)
    assert not log


def test_failed_backup_does_not_save(google_account: CloudAccount) -> None:
    profile = AccountProfile(account=google_account, created_at=datetime.now(UTC))
    log: list[str] = []

    def fail(_reason: str) -> None:
        raise ConfigurationBackupError("disk full")

    use_case = GoogleExportChange(
        repository=LoggingRepository(log, profile),
        status_of=lambda account: SyncStatus(account_id=account.id),
        back_up=fail,
    )
    with pytest.raises(ConfigurationBackupError):
        use_case.change(profile, GoogleExportFormat.LINKS)
    assert not log
