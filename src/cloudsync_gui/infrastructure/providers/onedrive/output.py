"""Recognizes the OneDrive client's progress messages.

The client has no machine-readable progress output, so the application
reads its log lines. The messages below are quoted in the client's official
documentation and were confirmed to exist in the v2.5.12 binary. Any other
line is simply not a status change.
"""

from enum import StrEnum


class OneDriveEvent(StrEnum):
    """A change in what the client is doing."""

    SYNC_STARTED = "sync_started"
    SYNC_COMPLETED = "sync_completed"


_MARKERS: tuple[tuple[str, OneDriveEvent], ...] = (
    ("Sync with Microsoft OneDrive is complete", OneDriveEvent.SYNC_COMPLETED),
    ("Starting a sync with Microsoft OneDrive", OneDriveEvent.SYNC_STARTED),
    ("Syncing changes from Microsoft OneDrive", OneDriveEvent.SYNC_STARTED),
    ("Performing initial synchronisation", OneDriveEvent.SYNC_STARTED),
)


def classify_line(text: str) -> OneDriveEvent | None:
    """Return the event a log line announces, or None for ordinary lines.

    Matching looks for the message anywhere in the line, so a timestamp or
    other prefix added by the client does not prevent recognition.
    """
    for marker, event in _MARKERS:
        if marker in text:
            return event
    return None
