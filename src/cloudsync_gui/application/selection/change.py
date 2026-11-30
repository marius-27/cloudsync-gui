"""Changing which folders of an account are synchronized (FR-03, D26)."""

import logging
from dataclasses import dataclass

from cloudsync_gui.application.accounts.disconnection import (
    AccountStillSyncingError,
    StatusReader,
)
from cloudsync_gui.application.errors import (
    InvalidSelectionError,
    SelectionNotSupportedError,
)
from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.models import (
    AccountProfile,
    SelectiveSync,
    selection_problem,
    supports_selection,
)

_log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True, kw_only=True)
class SelectionChange:
    """The "choose folders" use case.

    Saving deletes and copies nothing. A changed selection needs a full
    comparison of both sides, which the engine asks for before its next
    run and which only starts once the user has confirmed it (D26).
    """

    repository: AccountRepository
    status_of: StatusReader
    back_up: BackUp = no_backup
    """Called before the change is saved; if it fails, nothing is saved."""

    def change(
        self, profile: AccountProfile, selection: SelectiveSync
    ) -> AccountProfile:
        """Save ``profile`` with ``selection`` and return it.

        Raises:
            SelectionNotSupportedError: The engine cannot apply one yet.
            InvalidSelectionError: The service does not allow a folder name.
            AccountStillSyncingError: The account is synchronizing.
            ConfigurationBackupError: The settings could not be backed up.
        """
        if selection == profile.account.sync_target.selection:
            return profile
        if not selection.is_everything and not supports_selection(profile.provider):
            raise SelectionNotSupportedError(
                f"'{profile.display_name}' cannot synchronize only some folders yet."
            )
        problem = selection_problem(profile.provider, selection)
        if problem is not None:
            raise InvalidSelectionError(problem)
        if self.status_of(profile.account).is_active:
            raise AccountStillSyncingError(
                f"Stop synchronizing '{profile.display_name}' before choosing "
                "its folders."
            )
        updated = profile.with_selection(selection)
        self.back_up(f"before changing the folders of '{profile.display_name}'")
        self.repository.save(updated)
        _log.info("Account %s now synchronizes: %s", profile.id, selection)
        return updated
