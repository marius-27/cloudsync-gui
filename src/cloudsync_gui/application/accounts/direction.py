"""Changing an account's synchronization direction (FR-03, FR-07)."""

import logging
from dataclasses import dataclass

from cloudsync_gui.application.accounts.disconnection import (
    AccountStillSyncingError,
    StatusReader,
)
from cloudsync_gui.application.errors import ApplicationError
from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.models import (
    AccountProfile,
    DirectionChangeRisk,
    SyncDirection,
    direction_change_risks,
    needs_confirmation,
)

_log = logging.getLogger(__name__)


class DirectionChangeNotConfirmedError(ApplicationError):
    """The change can lose files and the user has not confirmed it."""


@dataclass(frozen=True, slots=True, kw_only=True)
class DirectionChange:
    """The "change synchronization direction" use case."""

    repository: AccountRepository
    status_of: StatusReader
    back_up: BackUp = no_backup
    """Called before the change is saved; if it fails, nothing is saved."""

    def risks(
        self, profile: AccountProfile, direction: SyncDirection
    ) -> list[DirectionChangeRisk]:
        """What the change would imply, to show before asking for it."""
        return direction_change_risks(
            profile.provider, profile.account.sync_target.direction, direction
        )

    def change(
        self,
        profile: AccountProfile,
        direction: SyncDirection,
        *,
        confirmed: bool = False,
    ) -> AccountProfile:
        """Save ``profile`` with its new direction and return it.

        The engine uses the new direction from its next start. A running
        synchronization is never changed underneath: stop it first.

        Raises:
            AccountStillSyncingError: The account is synchronizing.
            DirectionChangeNotConfirmedError: The change can delete or
                overwrite files and ``confirmed`` is not set.
            ConfigurationBackupError: The settings could not be backed up.
        """
        if self.status_of(profile.account).is_active:
            raise AccountStillSyncingError(
                f"Stop synchronizing '{profile.display_name}' before changing "
                "its direction."
            )
        if needs_confirmation(self.risks(profile, direction)) and not confirmed:
            raise DirectionChangeNotConfirmedError(
                "This change can delete or overwrite files and must be confirmed."
            )
        updated = profile.with_direction(direction)
        self.back_up(f"before changing the direction of '{profile.display_name}'")
        self.repository.save(updated)
        _log.info(
            "Account %s now synchronizes %s (was %s)",
            profile.id,
            direction.value,
            profile.account.sync_target.direction.value,
        )
        return updated
