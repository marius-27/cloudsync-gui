"""Recognizes the OneDrive client's progress messages.

The client has no machine-readable progress output, so the application
reads its log lines. The messages below are quoted in the client's official
documentation and were confirmed to exist in the v2.5.12 binary. Any other
line is simply not a status change.
"""

import posixpath
import re
from dataclasses import dataclass
from enum import StrEnum

from cloudsync_gui.domain.models import (
    PreviewAction,
    PreviewTally,
    StorageUsage,
    SyncPreview,
    TransferSummary,
)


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


def unsupported_item_notice(text: str) -> str | None:
    """An item the client v2.5.12 says it could not synchronize.

    This is based on the client's output, not an inventory of OneDrive.
    Some messages are emitted only with ``--verbose``.
    """
    line = text.strip()
    if " - invalid name (" in line and "Skipping " in line:
        return line[line.index("Skipping ") :]
    if " is not supported by this client" in line and (
        "Microsoft OneNote Notebook" in line or "The OneDrive item '" in line
    ):
        return line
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


_NETWORK_MARKERS = (
    "Unable to reach the Microsoft OneDrive API service",
    "Cannot connect to the Microsoft OneDrive Service",
    "Microsoft OneDrive service is not reachable",
    "Internet connectivity to Microsoft OneDrive service has been interrupted",
)
"""Client v2.5.12 messages for an unreachable service (main.d, onedrive.d).
``--sync`` started with the network cut off printed the first two and
exited with 1; ``--monitor`` prints the others and keeps trying itself."""

_NETWORK_RESTORED = (
    "Internet connectivity to Microsoft OneDrive service has been restored"
)


def is_network_failure(text: str) -> bool:
    """Whether a client log line says OneDrive could not be reached."""
    return any(marker in text for marker in _NETWORK_MARKERS)


def is_network_restored(text: str) -> bool:
    """Whether the client says it reaches OneDrive again (``--monitor``)."""
    return _NETWORK_RESTORED in text


_THROTTLED_MARKERS = (
    "Handling a Microsoft Graph API HTTP 429 Response Code (Too Many Requests)",
    "when attempting to query the Microsoft Graph API Service - retrying "
    "applicable request in 30 seconds",
)
"""Client v2.5.12 messages (onedrive.d) when Microsoft refuses requests for
a while: HTTP 429 (printed with ``--verbose`` only, which the application
uses), and 500/502/503/504, retried after 30 s. The client waits for as long
as Microsoft asks (``Retry-After``) and tries again for about a year, so a
run is slowed down, never stopped, by it."""


def is_throttled(text: str) -> bool:
    """Whether a client log line says Microsoft is slowing it down."""
    return any(marker in text for marker in _THROTTLED_MARKERS)


_RESYNC_MARKERS = ("--resync is required", "--resync is needed")
"""The client v2.5.12 asks for a full resynchronization with messages such as
"An application configuration change has been detected where a --resync is
required" or "A database consistency issue … A --resync is needed …". The
mere check ("checking if --resync needed") is not a request."""


def is_resync_request(text: str) -> bool:
    """Whether a log line says the client refuses to go on without --resync."""
    return any(marker in text for marker in _RESYNC_MARKERS)


_DATABASE_DAMAGED_MARKERS = (
    "The database file appears to be corrupt",
    "does not appear to be a valid SQLite database",
    "The local item database schema does not match",
    "database disk image is malformed",
    "file is not a database",
)
"""Client v2.5.12 (``src/itemdb.d``) when its database cannot be used: on
opening it (SQLite error 11 or 26, or a table not laid out as this version
expects), and SQLite's own words when a statement later meets the damage
("A database statement execution error occurred: database disk image is
malformed"). Errors such as a full disk are not damage."""


def is_database_damaged(text: str) -> bool:
    """Whether a log line says the client's database is damaged."""
    return any(marker in text for marker in _DATABASE_DAMAGED_MARKERS)


_BIG_DELETE_MARKER = "An attempt to remove a large volume of data from OneDrive"
"""Client v2.5.12 (checked in the binary): "ERROR: An attempt to remove a
large volume of data from OneDrive has been detected. Exiting client to
preserve your data on Microsoft OneDrive", followed by "ERROR: To delete a
large volume of data use --force or increase the config value
'classify_as_big_delete' to a larger value"."""


def is_big_delete(text: str) -> bool:
    """Whether a log line says the client stopped at the deletion limit
    (``classify_as_big_delete``) without deleting anything online."""
    return _BIG_DELETE_MARKER in text


_SAFE_BACKUP = re.compile(
    r"The local item is out-of-sync with OneDrive, (?P<action>renaming|preserving) "
    r"to preserve existing file and prevent local data loss: (?P<paths>.+)$"
)


@dataclass(frozen=True, slots=True)
class SafeBackup:
    """The client kept this computer's version of ``path`` as ``backup``.

    Both are as the client names them, relative to the synchronized folder
    (it runs from inside it). ``online_at_path``: the online version takes
    ``path`` (a replacement); otherwise the item was deleted online and
    only the backup remains.
    """

    path: str
    backup: str
    online_at_path: bool


def safe_backup(text: str) -> SafeBackup | None:
    """The version a log line says the client set aside, if any.

    Client v2.5.12 (``safeBackup`` in src/util.d), at ``--verbose``: "The
    local item is out-of-sync with OneDrive, preserving|renaming to
    preserve existing file and prevent local data loss: <path> ->
    <stem>-<device>-safeBackup-<nnnn><ext>". "preserving" keeps the name
    for the online version (a file changed on both sides, or replaced);
    "renaming" is used when the item was deleted online. ``" -> "`` may
    occur in names, so the split is the one whose right side is the
    backup name of its left side.
    """
    found = _SAFE_BACKUP.search(text)
    if found is None:
        return None
    paths = found["paths"]
    start = 0
    while (arrow := paths.find(" -> ", start)) >= 0:
        path, backup = paths[:arrow], paths[arrow + 4 :]
        stem, extension = posixpath.splitext(path)
        pattern = rf"{re.escape(stem)}-.+-safeBackup-\d{{4}}{re.escape(extension)}"
        if path and re.fullmatch(pattern, backup, re.DOTALL):
            return SafeBackup(path, backup, found["action"] == "preserving")
        start = arrow + 1
    return None


_DRY_RUN_ACTIONS: tuple[tuple[str, PreviewAction], ...] = (
    ("Uploading new file: ", PreviewAction.UPLOAD),
    ("Uploading modified file: ", PreviewAction.UPLOAD),
    ("Downloading file: ", PreviewAction.DOWNLOAD),
    ("Deleting local file: ", PreviewAction.DELETE_LOCAL),
    ("Deleting local directory: ", PreviewAction.DELETE_LOCAL),
    ("Deleting item from Microsoft OneDrive: ", PreviewAction.DELETE_ONLINE),
    ("Deleting online file from Microsoft OneDrive: ", PreviewAction.DELETE_ONLINE),
    ("Deleting online folder from Microsoft OneDrive: ", PreviewAction.DELETE_ONLINE),
)
"""Action messages of client v2.5.12 (checked in the binary). With
``--dry-run`` the client prints what it would do with the same messages."""


class DryRunReader:
    """Turns the lines of ``onedrive --sync --dry-run`` into a preview."""

    def __init__(self) -> None:
        self._tally = PreviewTally()

    def feed(self, text: str) -> None:
        stripped = text.strip()
        for prefix, action in _DRY_RUN_ACTIONS:
            if stripped.startswith(prefix):
                path = stripped.removeprefix(prefix).split(" ... ", 1)[0].strip()
                self._tally.add(action, path)
                return

    def result(self) -> SyncPreview:
        return self._tally.result()


_TRANSFERS: tuple[tuple[str, str, str], ...] = (
    ("Uploading new file: ", " ... done", "uploaded"),
    ("Uploading modified file: ", " ... done", "uploaded"),
    ("Downloading file: ", " ... done", "downloaded"),
    ("Deleting local file: ", "", "deleted_locally"),
    ("Deleting local directory: ", "", "deleted_locally"),
    ("Deleting item from Microsoft OneDrive: ", "", "deleted_online"),
    ("Deleting online file from Microsoft OneDrive: ", "", "deleted_online"),
    ("Deleting online folder from Microsoft OneDrive: ", "", "deleted_online"),
)
"""Client v2.5.12 (src/sync.d), printed without ``--verbose``: a transfer as
one line ending "... done" (or "... failed!", not counted), a deletion as
it is made."""


class TransferCounter:
    """Counts what the client reports doing, until :meth:`take` is called.

    The client does not report sizes, so no byte total is kept.
    """

    def __init__(self) -> None:
        self._counts = dict.fromkeys(
            ("uploaded", "downloaded", "deleted_locally", "deleted_online"), 0
        )

    def feed(self, text: str) -> bool:
        """Count the line if it reports a finished transfer or deletion."""
        if text.startswith("DRY-RUN"):
            return False
        for prefix, ending, key in _TRANSFERS:
            if prefix in text and text.rstrip().endswith(ending):
                self._counts[key] += 1
                return True
        return False

    @property
    def done(self) -> int:
        """Files and folders handled so far in this cycle."""
        return sum(self._counts.values())

    @property
    def counted(self) -> bool:
        return any(self._counts.values())

    def take(self) -> TransferSummary:
        """What was counted since the last call; counting starts again."""
        summary = TransferSummary(**self._counts)
        self._counts = dict.fromkeys(self._counts, 0)
        return summary


_QUOTA_LINE = re.compile(
    r"^(?P<name>Deleted|Remaining|Total|Used):\s+.*\((?P<bytes>\d+) bytes\)\s*$"
)
_QUOTA_FIELDS = {
    "Total": "total",
    "Used": "used",
    "Remaining": "free",
    "Deleted": "trashed",
}


def parse_quota(text: str) -> StorageUsage:
    """``onedrive --display-quota`` output (client v2.5.12, src/sync.d)::

        Deleted:   0.12 GB (123456 bytes)
        Remaining: 1012.3 GB (1086999999999 bytes)
        Total:     1024 GB (1099511627776 bytes)
        Used:      11.6 GB (12345678901 bytes)

    Raises:
        ValueError: No figure was found (e.g. "quota information is being
            restricted for this Drive ID").
    """
    values: dict[str, int] = {}
    for line in text.splitlines():
        found = _QUOTA_LINE.match(line.strip())
        if found is not None:
            values[_QUOTA_FIELDS[found["name"]]] = int(found["bytes"])
    if not values:
        raise ValueError("OneDrive did not report any storage figure.")
    return StorageUsage(**values)


_FREE_SPACE = re.compile(r"Remaining Free Space:\s+.*\((?P<bytes>\d+) bytes\)")


def free_space(text: str) -> int | None:
    """The free space a run reports when it starts (``--verbose``), if any."""
    found = _FREE_SPACE.search(text)
    return int(found["bytes"]) if found else None
