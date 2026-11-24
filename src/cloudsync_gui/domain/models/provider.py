"""Cloud services supported by the application."""

from enum import StrEnum


class ProviderType(StrEnum):
    """A cloud storage service.

    The values are stable identifiers that will be stored in configuration
    files, so they must never change once released.
    """

    ONEDRIVE = "onedrive"
    GOOGLE_DRIVE = "google_drive"
