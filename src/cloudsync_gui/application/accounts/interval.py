"""Changing how often an account checks the cloud for changes."""

import logging
from dataclasses import dataclass

from cloudsync_gui.application.errors import ApplicationError
from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import AccountProfile

_log = logging.getLogger(__name__)


class InvalidIntervalError(ApplicationError):
    """The interval is outside what the account's service allows."""


@dataclass(frozen=True, slots=True, kw_only=True)
class IntervalChange:
    """The "change synchronization interval" use case.

    Unlike the direction, the interval cannot cause any file to be lost, so
    it may be changed at any time; a running engine uses it from its next
    start.
    """

    repository: AccountRepository
    back_up: BackUp = no_backup
    """Called before the change is saved; if it fails, nothing is saved."""

    def change(self, profile: AccountProfile, seconds: int) -> AccountProfile:
        """Save ``profile`` with the new interval and return it.

        Raises:
            InvalidIntervalError: Too short for the service, or over a day.
            ConfigurationBackupError: The settings could not be backed up.
        """
        try:
            updated = profile.with_interval(seconds)
        except DomainValidationError as error:
            raise InvalidIntervalError(str(error)) from error
        self.back_up(f"before changing the interval of '{profile.display_name}'")
        self.repository.save(updated)
        _log.info("Account %s now checks every %d s", profile.id, seconds)
        return updated
