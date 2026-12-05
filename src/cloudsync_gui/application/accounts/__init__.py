"""Use cases and contracts for managing cloud accounts."""

from cloudsync_gui.application.accounts.authorization import (
    AuthorizationResult,
    AuthorizationSession,
    ResultCallback,
    UrlCallback,
)
from cloudsync_gui.application.accounts.deletion_limit import (
    DeletionLimitChange,
    InvalidDeletionLimitError,
)
from cloudsync_gui.application.accounts.direction import (
    DirectionChange,
    DirectionChangeNotConfirmedError,
)
from cloudsync_gui.application.accounts.disconnection import (
    AccessRevoker,
    AccountDataCleanup,
    AccountDataRemovalError,
    AccountDisconnection,
    AccountStillSyncingError,
    RevocationCallback,
    RevocationResult,
)
from cloudsync_gui.application.accounts.interval import (
    IntervalChange,
    InvalidIntervalError,
)

__all__ = [
    "AccessRevoker",
    "AccountDataCleanup",
    "AccountDataRemovalError",
    "AccountDisconnection",
    "AccountStillSyncingError",
    "AuthorizationResult",
    "AuthorizationSession",
    "DeletionLimitChange",
    "DirectionChange",
    "DirectionChangeNotConfirmedError",
    "IntervalChange",
    "InvalidDeletionLimitError",
    "InvalidIntervalError",
    "ResultCallback",
    "RevocationCallback",
    "RevocationResult",
    "UrlCallback",
]
