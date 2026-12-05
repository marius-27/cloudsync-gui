"""The state of an account's synchronization and the moves allowed between states."""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Self

from cloudsync_gui.domain.errors import (
    DomainValidationError,
    InvalidStateTransitionError,
)
from cloudsync_gui.domain.models.account import AccountId
from cloudsync_gui.domain.models.transfers import TransferSummary


class SyncState(StrEnum):
    """Lifecycle of an account's synchronization."""

    STOPPED = "stopped"
    """No engine process is running for the account."""
    STARTING = "starting"
    """The engine is being launched."""
    IDLE = "idle"
    """Active, waiting for changes or for the next scheduled run."""
    SYNCING = "syncing"
    """Files are being compared or transferred."""
    STOPPING = "stopping"
    """The engine has been asked to stop."""
    ERROR = "error"
    """The synchronization failed and needs attention."""


ALLOWED_TRANSITIONS: dict[SyncState, frozenset[SyncState]] = {
    SyncState.STOPPED: frozenset({SyncState.STARTING}),
    SyncState.STARTING: frozenset(
        {SyncState.IDLE, SyncState.SYNCING, SyncState.STOPPING, SyncState.ERROR}
    ),
    SyncState.IDLE: frozenset({SyncState.SYNCING, SyncState.STOPPING, SyncState.ERROR}),
    SyncState.SYNCING: frozenset({SyncState.IDLE, SyncState.STOPPING, SyncState.ERROR}),
    SyncState.STOPPING: frozenset({SyncState.STOPPED, SyncState.ERROR}),
    SyncState.ERROR: frozenset({SyncState.STARTING, SyncState.STOPPED}),
}
"""For each state, the states it may move to next."""

_ENGINE_REPORTED = frozenset(
    {SyncState.STARTING, SyncState.IDLE, SyncState.SYNCING, SyncState.ERROR}
)
"""States reported while an engine runs (or starts) or after it failed: the
only ones that can be offline or rate limited."""


@dataclass(frozen=True, slots=True, kw_only=True)
class SyncStatus:
    """A snapshot of one account's synchronization.

    Instances never change: every transition returns a new ``SyncStatus``.
    """

    account_id: AccountId
    state: SyncState = SyncState.STOPPED
    last_sync_at: datetime | None = None
    error_message: str | None = None
    warning_message: str | None = None
    """A non-fatal limitation reported during the most recent run, if any."""
    sign_in_required: bool = False
    """The error is an expired, revoked or missing sign-in (FR-01).

    Retrying cannot fix it; the user has to sign in again. Only an error
    state can require it.
    """
    reconciliation_required: bool = False
    """Two-way synchronization needs a first, full comparison of both sides
    (an initial reconciliation, ``rclone bisync --resync``) that only runs
    once the user has confirmed it. Only an error state can require it."""
    last_transfers: TransferSummary | None = None
    """What the most recent run carried and deleted, once one has ended;
    None before any (or for an engine that does not report it)."""
    deletion_limit_exceeded: bool = False
    """The run stopped without deleting anything because it would have
    deleted more than the account's deletion limit (FR-07). Only a single
    run the user confirms may go past it (D23). Only an error state can
    have it."""
    offline: bool = False
    """The service could not be reached: the network (or the service) is
    down. A failed run is retried; a continuous engine keeps running and
    tries again by itself, so an active state can be offline too. A stopped
    engine reports nothing, so it is never offline."""
    rate_limited: bool = False
    """The service slowed the account down: it refused requests for a while
    (HTTP 429, Google's "rate limit exceeded"). The engine waits and tries
    again by itself; a run that failed for it is retried later than other
    failures. Like ``offline``, only engine-reported states have it."""
    restart_pending: bool = False
    """A continuous engine ended unexpectedly and is started again by itself
    after a wait; stopping the account cancels that. Only an error state
    can have it."""

    def __post_init__(self) -> None:
        if self.last_sync_at is not None and self.last_sync_at.tzinfo is None:
            raise DomainValidationError("last_sync_at must be timezone-aware")
        if self.state is SyncState.ERROR and not self.error_message:
            raise DomainValidationError("An error state needs an error message")
        if self.state is not SyncState.ERROR and self.error_message is not None:
            raise DomainValidationError("Only an error state has an error message")
        if self.sign_in_required and self.state is not SyncState.ERROR:
            raise DomainValidationError("Only an error state can require a sign-in")
        if self.reconciliation_required and self.state is not SyncState.ERROR:
            raise DomainValidationError(
                "Only an error state can require a reconciliation"
            )
        if self.deletion_limit_exceeded and self.state is not SyncState.ERROR:
            raise DomainValidationError(
                "Only an error state can exceed the deletion limit"
            )
        if self.offline and self.state not in _ENGINE_REPORTED:
            raise DomainValidationError(
                f"A {self.state} synchronization cannot be offline"
            )
        if self.rate_limited and self.state not in _ENGINE_REPORTED:
            raise DomainValidationError(
                f"A {self.state} synchronization cannot be rate limited"
            )
        if self.restart_pending and self.state is not SyncState.ERROR:
            raise DomainValidationError(
                "Only an error state can wait to be started again"
            )

    @property
    def is_active(self) -> bool:
        """Whether an engine process is running or about to run."""
        return self.state not in {SyncState.STOPPED, SyncState.ERROR}

    def can_transition_to(self, state: SyncState) -> bool:
        """Whether moving to ``state`` is allowed from the current state."""
        return state in ALLOWED_TRANSITIONS[self.state]

    def transition_to(self, state: SyncState) -> Self:
        """Return the status after moving to ``state`` (not to ERROR).

        Use :meth:`fail` to enter the error state and :meth:`finish_sync`
        to complete a synchronization.
        """
        if state is SyncState.ERROR:
            raise InvalidStateTransitionError("Use fail() to enter the error state")
        self._check_transition(state)
        return replace(
            self,
            state=state,
            error_message=None,
            sign_in_required=False,
            reconciliation_required=False,
            deletion_limit_exceeded=False,
            restart_pending=False,
            offline=self.offline and state in _ENGINE_REPORTED,
            rate_limited=self.rate_limited and state in _ENGINE_REPORTED,
        )

    def finish_sync(self, finished_at: datetime) -> Self:
        """Return the status after a successful synchronization."""
        if self.state is not SyncState.SYNCING:
            raise InvalidStateTransitionError(
                f"Only a running sync can finish, not one in state {self.state}"
            )
        return replace(
            self,
            state=SyncState.IDLE,
            last_sync_at=finished_at,
            offline=False,
            rate_limited=False,
        )

    def fail(
        self,
        message: str,
        *,
        sign_in_required: bool = False,
        reconciliation_required: bool = False,
        deletion_limit_exceeded: bool = False,
        offline: bool = False,
        rate_limited: bool = False,
    ) -> Self:
        """Return the status after a failure described by ``message``.

        ``sign_in_required`` marks failures only a new sign-in can fix, and
        ``reconciliation_required`` those only a confirmed initial
        reconciliation can, and ``deletion_limit_exceeded`` a run stopped
        at the deletion limit, ``offline`` one that could not reach the
        service, and ``rate_limited`` one the service slowed down.
        """
        self._check_transition(SyncState.ERROR)
        return replace(
            self,
            state=SyncState.ERROR,
            error_message=message,
            sign_in_required=sign_in_required,
            reconciliation_required=reconciliation_required,
            deletion_limit_exceeded=deletion_limit_exceeded,
            offline=offline,
            rate_limited=rate_limited,
            restart_pending=False,
        )

    def _check_transition(self, state: SyncState) -> None:
        if not self.can_transition_to(state):
            raise InvalidStateTransitionError(
                f"Cannot move from {self.state} to {state}"
            )
