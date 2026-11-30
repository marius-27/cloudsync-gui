"""Backing up the application's settings before a risky change (D22)."""

from collections.abc import Callable

type BackUp = Callable[[str], object]
"""Saves a copy of the settings and synchronization state, giving the
reason (e.g. "before removing account 'Work'"). Raises
:class:`~cloudsync_gui.application.errors.ConfigurationBackupError` when it
cannot: the change that was to follow must then not be made."""


def no_backup(_reason: str) -> None:
    """For tests and tools that keep no backups."""
