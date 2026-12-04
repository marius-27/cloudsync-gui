"""The synchronization status every provider keeps for its accounts."""

from collections.abc import Callable

from cloudsync_gui.domain.models import (
    AccountId,
    SyncConflict,
    SyncStatus,
    TransferProgress,
)

type StatusListener = Callable[[SyncStatus], None]
type ConflictListener = Callable[[tuple[SyncConflict, ...]], None]
type ProgressListener = Callable[[AccountId, TransferProgress | None], None]
"""Told how far an account's transfer is while it runs; None once it ends."""
"""Told about files an engine found changed on both sides, as it reports
them; each conflict is reported once."""


class StatusBook:
    """The latest SyncStatus of each account, announced when it changes.

    Shared by the provider adapters so that every engine reports its
    progress the same way: an account never seen is stopped, and the
    listener hears about a status only when it differs from the last one.
    """

    def __init__(self, on_changed: StatusListener | None = None) -> None:
        self._on_changed = on_changed
        self._statuses: dict[AccountId, SyncStatus] = {}

    def get(self, account_id: AccountId) -> SyncStatus:
        """The account's status; stopped if nothing is known about it."""
        return self._statuses.get(account_id, SyncStatus(account_id=account_id))

    def find(self, account_id: AccountId) -> SyncStatus | None:
        """The account's status, or None if it was never set."""
        return self._statuses.get(account_id)

    def set(self, status: SyncStatus) -> None:
        """Record ``status`` and tell the listener if anything changed."""
        previous = self._statuses.get(status.account_id)
        self._statuses[status.account_id] = status
        if status != previous and self._on_changed is not None:
            self._on_changed(status)

    def fail(
        self,
        account_id: AccountId,
        message: str,
        *,
        sign_in_required: bool = False,
        reconciliation_required: bool = False,
        deletion_limit_exceeded: bool = False,
    ) -> None:
        """Move an account whose status was set before into the error state.

        Raises:
            KeyError: No status was ever set for the account.
        """
        self.set(
            self._statuses[account_id].fail(
                message,
                sign_in_required=sign_in_required,
                reconciliation_required=reconciliation_required,
                deletion_limit_exceeded=deletion_limit_exceeded,
            )
        )


class DryRunProblems:
    """Passes a dry run's lines on, noting why it could fail.

    The result keeps only the last lines, so a sign-in refused or a service
    out of reach early in the run is noted as the lines go by.
    """

    def __init__(
        self,
        feed: Callable[[str], object],
        is_authentication_failure: Callable[[str], bool],
        is_network_failure: Callable[[str], bool],
    ) -> None:
        self._feed = feed
        self._is_authentication_failure = is_authentication_failure
        self._is_network_failure = is_network_failure
        self.sign_in_lost = False
        self.offline = False

    def feed(self, text: str) -> None:
        self._feed(text)
        if self._is_authentication_failure(text):
            self.sign_in_lost = True
        elif self._is_network_failure(text):
            self.offline = True
