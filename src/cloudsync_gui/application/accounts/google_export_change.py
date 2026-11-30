"""Changing the local format of native Google documents."""

from dataclasses import dataclass

from cloudsync_gui.application.accounts.disconnection import (
    AccountStillSyncingError,
    StatusReader,
)
from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.models import AccountProfile, GoogleExportFormat, ProviderType


@dataclass(frozen=True, slots=True, kw_only=True)
class GoogleExportChange:
    """Save a confirmed change after stopping the account and backing it up."""

    repository: AccountRepository
    status_of: StatusReader
    back_up: BackUp = no_backup

    def change(
        self, profile: AccountProfile, export_format: GoogleExportFormat
    ) -> AccountProfile:
        if profile.provider is not ProviderType.GOOGLE_DRIVE:
            raise ValueError("Google document formats apply only to Google Drive")
        if export_format == profile.account.sync_target.google_export_format:
            return profile
        if self.status_of(profile.account).is_active:
            raise AccountStillSyncingError(
                f"Stop synchronizing '{profile.display_name}' before changing formats."
            )
        updated = profile.with_google_export_format(export_format)
        self.back_up(f"before changing document formats of '{profile.display_name}'")
        self.repository.save(updated)
        return updated
