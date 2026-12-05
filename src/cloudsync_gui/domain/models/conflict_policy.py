"""What an account's engine does by itself with a conflict (FR-08, D33).

Only engines offering such a choice get one. rclone bisync does
(``--conflict-resolve``); whatever the policy, the losing version is kept
beside the file as ``<name>.conflict<n>`` and the conflict is still listed,
so a decision can be changed. The OneDrive client has no safe choice: it
always gives the file's name to the online version and keeps this
computer's as a ``safeBackup`` copy.
"""

from enum import StrEnum

from cloudsync_gui.domain.models.provider import ProviderType


class ConflictPolicy(StrEnum):
    ASK = "ask"
    """No winner: both versions are kept renamed, and the user decides."""
    NEWER = "newer"
    """The more recently changed version keeps the file's name."""
    LOCAL = "local"
    """This computer's version keeps the file's name."""
    ONLINE = "online"
    """The online version keeps the file's name."""


DEFAULT_CONFLICT_POLICY = ConflictPolicy.ASK


def supports_conflict_policy(provider: ProviderType) -> bool:
    """Whether the service's engine can be told how to settle conflicts."""
    return provider is ProviderType.GOOGLE_DRIVE
