"""Cloud services supported by the application."""

from enum import StrEnum


class ProviderType(StrEnum):
    """A cloud storage service.

    The values are stable identifiers that will be stored in configuration
    files, so they must never change once released.
    """

    ONEDRIVE = "onedrive"
    GOOGLE_DRIVE = "google_drive"


DEFAULT_SYNC_INTERVAL = 300
"""Seconds between two checks for online changes, unless the user changes it."""

MAXIMUM_SYNC_INTERVAL = 24 * 60 * 60

_MINIMUM_SYNC_INTERVALS = {
    # The onedrive client (v2.5.12) ignores anything shorter, silently
    # falling back to 300 ("Invalid value … using default value").
    ProviderType.ONEDRIVE: 300,
    # Placeholder until the Google Drive scheduler (stage 11) settles it.
    ProviderType.GOOGLE_DRIVE: 300,
}


def minimum_sync_interval(provider: ProviderType) -> int:
    """The shortest interval, in seconds, the service's engine accepts."""
    return _MINIMUM_SYNC_INTERVALS[provider]
