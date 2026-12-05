"""Changing above how many deletions an account's runs stop (FR-07)."""

import logging
from dataclasses import dataclass

from cloudsync_gui.application.errors import ApplicationError
from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import AccountProfile

_log = logging.getLogger(__name__)


class InvalidDeletionLimitError(ApplicationError):
    """The limit is outside what the account's service accepts."""


@dataclass(frozen=True, slots=True, kw_only=True)
class DeletionLimitChange:
    """The "change deletion limit" use case.

    A safety setting: changing it deletes nothing by itself, so it may be
    changed at any time; a running engine uses it from its next start.
    """

    repository: AccountRepository
    back_up: BackUp = no_backup
    """Called before the change is saved; if it fails, nothing is saved."""

    def change(self, profile: AccountProfile, limit: int) -> AccountProfile:
        """Save ``profile`` with the new limit and return it.

        Raises:
            InvalidDeletionLimitError: Outside the service's range.
            ConfigurationBackupError: The settings could not be backed up.
        """
        try:
            updated = profile.with_deletion_limit(limit)
        except DomainValidationError as error:
            raise InvalidDeletionLimitError(str(error)) from error
        self.back_up(f"before changing the deletion limit of '{profile.display_name}'")
        self.repository.save(updated)
        _log.info("Account %s now stops above %d deletions", profile.id, limit)
        return updated
