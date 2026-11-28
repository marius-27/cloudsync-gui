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
    # Decided in stage 11 (D17): every bisync run lists the whole Drive
    # folder, so more often would mostly spend API quota; local changes
    # trigger an earlier run anyway.
    ProviderType.GOOGLE_DRIVE: 300,
}


def minimum_sync_interval(provider: ProviderType) -> int:
    """The shortest interval, in seconds, the service's engine accepts."""
    return _MINIMUM_SYNC_INTERVALS[provider]


_DELETION_LIMITS = {
    # Items in one locally deleted folder (the client's
    # classify_as_big_delete; its own default is 1000). D21: 100.
    ProviderType.ONEDRIVE: (100, 1, 100_000),
    # Percent of the files on either side, for two-way runs (bisync
    # --max-delete; rclone's default). D21: 50.
    ProviderType.GOOGLE_DRIVE: (50, 1, 100),
}
"""Default, lowest and highest deletion limit per service (FR-07)."""


def default_deletion_limit(provider: ProviderType) -> int:
    """Above this, a run stops before deleting anything (D21)."""
    return _DELETION_LIMITS[provider][0]


def deletion_limit_range(provider: ProviderType) -> tuple[int, int]:
    """The lowest and highest deletion limit the service's engine accepts.

    OneDrive counts the items in one locally deleted folder; Google Drive
    the percentage of files deleted on either side of a two-way run.
    """
    _, lowest, highest = _DELETION_LIMITS[provider]
    return lowest, highest
