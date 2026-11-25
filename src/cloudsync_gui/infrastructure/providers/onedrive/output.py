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
    ACTIVITY = "activity"
    """Files are being transferred or a local change was noticed, possibly
    between two monitor cycles, where no completion message follows."""


_MARKERS: tuple[tuple[str, OneDriveEvent], ...] = (
    ("Sync with Microsoft OneDrive is complete", OneDriveEvent.SYNC_COMPLETED),
    ("Starting a sync with Microsoft OneDrive", OneDriveEvent.SYNC_STARTED),
    ("Syncing changes from Microsoft OneDrive", OneDriveEvent.SYNC_STARTED),
    ("Performing initial synchronisation", OneDriveEvent.SYNC_STARTED),
)


_ACTIVITY_PREFIXES = (
    "[M] ",
    "Uploading",
    "Downloading",
    "Deleting local",
    "Deleting online",
    "Deleting item from Microsoft OneDrive",
)
"""Line beginnings of client v2.5.12 for transfers and noticed local changes
("[M] Local file changed: …", "Uploading new file: …", "Downloading file: …",
"Deleting local file: …"), checked in the binary."""


def classify_line(text: str) -> OneDriveEvent | None:
    """Return the event a log line announces, or None for ordinary lines.

    Cycle messages are looked for anywhere in the line, so a timestamp or
    other prefix added by the client does not prevent recognition; activity
    is recognised by how the (stripped) line begins.
    """
    for marker, event in _MARKERS:
        if marker in text:
            return event
    stripped = text.lstrip()
    if stripped.startswith(_ACTIVITY_PREFIXES):
        return OneDriveEvent.ACTIVITY
    return None


_AUTHENTICATION_MARKERS = ("--reauth", "re-authorise", "invalid_grant")
"""Every message of client v2.5.12 that requires a new sign-in mentions
``--reauth`` (checked in the binary), e.g. "ERROR: You will need to issue a
--reauth and re-authorise this client to obtain a fresh auth token."."""


def is_authentication_failure(text: str) -> bool:
    """Whether a log line says the account's sign-in is no longer valid.

    The routine "OAuth2 Access Token has expired. Must generate a new …"
    message is not one: the client renews access tokens by itself.
    """
    return any(marker in text for marker in _AUTHENTICATION_MARKERS)


_RESYNC_MARKERS = ("--resync is required", "--resync is needed")
"""The client v2.5.12 asks for a full resynchronization with messages such as
"An application configuration change has been detected where a --resync is
required" or "A database consistency issue … A --resync is needed …". The
mere check ("checking if --resync needed") is not a request."""


def is_resync_request(text: str) -> bool:
    """Whether a log line says the client refuses to go on without --resync."""
    return any(marker in text for marker in _RESYNC_MARKERS)
