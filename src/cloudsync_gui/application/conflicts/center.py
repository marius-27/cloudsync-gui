"""Collects the conflicts engines report and applies the user's decisions."""

import logging
from collections.abc import Callable, Iterable
from datetime import datetime

from cloudsync_gui.application.errors import ConflictResolutionError
from cloudsync_gui.domain.contracts import ConflictResolver, ConflictStore
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ConflictChoice,
    SyncConflict,
    SyncState,
)

_log = logging.getLogger(__name__)

BUSY_STATES = frozenset({SyncState.STARTING, SyncState.SYNCING, SyncState.STOPPING})
"""While the engine compares or transfers, files must not move under it."""


def _same(a: SyncConflict, b: SyncConflict) -> bool:
    """The same report: one file, with its versions in the same places."""
    return (
        a.account_id == b.account_id
        and a.path == b.path
        and a.local_copy == b.local_copy
        and a.online_copy == b.online_copy
    )


class ConflictCenter:
    """The open conflicts of every account, and the resolved ones (D32).

    Conflicts are kept per account by a :class:`ConflictStore`, loaded on
    first use. A report already open is not added twice. ``on_changed`` is
    told the account whose conflicts changed.
    """

    def __init__(
        self,
        store: ConflictStore,
        resolver: ConflictResolver,
        *,
        state_of: Callable[[CloudAccount], SyncState],
        clock: Callable[[], datetime],
        on_changed: Callable[[AccountId], None] = lambda _: None,
    ) -> None:
        self._store = store
        self._resolver = resolver
        self._state_of = state_of
        self._clock = clock
        self._on_changed = on_changed
        self._conflicts: dict[AccountId, list[SyncConflict]] = {}

    def _of(self, account_id: AccountId) -> list[SyncConflict]:
        if account_id not in self._conflicts:
            try:
                self._conflicts[account_id] = list(self._store.load(account_id))
            except OSError as error:
                _log.error("Could not read the conflicts of %s: %s", account_id, error)
                self._conflicts[account_id] = []
        return self._conflicts[account_id]

    def _save(self, account_id: AccountId) -> None:
        try:
            self._store.save(account_id, self._of(account_id))
        except OSError as error:
            # Kept in memory: the versions are on disk either way.
            _log.error("Could not save the conflicts of %s: %s", account_id, error)

    def record(self, reported: Iterable[SyncConflict]) -> None:
        """Remember newly reported conflicts (from an engine's listener)."""
        changed: set[AccountId] = set()
        for conflict in reported:
            known = self._of(conflict.account_id)
            if conflict.is_resolved or any(
                not old.is_resolved and _same(old, conflict) for old in known
            ):
                continue
            known.append(conflict)
            changed.add(conflict.account_id)
        for account_id in sorted(changed):
            self._save(account_id)
            self._on_changed(account_id)

    def open_conflicts(self, account_id: AccountId) -> tuple[SyncConflict, ...]:
        """The account's conflicts awaiting a decision, oldest first."""
        return tuple(c for c in self._of(account_id) if not c.is_resolved)

    def history(self, account_id: AccountId) -> tuple[SyncConflict, ...]:
        """The account's resolved conflicts, most recently resolved first."""
        resolved = [c for c in self._of(account_id) if c.is_resolved]
        return tuple(
            sorted(resolved, key=lambda c: c.resolved_at or c.detected_at, reverse=True)
        )

    def choices(self, conflict: SyncConflict) -> tuple[ConflictChoice, ...]:
        """The decisions that can be carried out for ``conflict`` now."""
        return tuple(
            choice
            for choice in ConflictChoice
            if self._resolver.supports(choice)
            and self._resolver.can_resolve(conflict, choice)
        )

    def resolve(
        self, account: CloudAccount, conflict: SyncConflict, choice: ConflictChoice
    ) -> SyncConflict:
        """Carry out ``choice`` and record it as resolved.

        Raises:
            ConflictResolutionError: The conflict is not open, the choice is
                not possible, the account is busy, or the files could not
                be arranged (they are then as they were, where possible).
        """
        known = self._of(account.id)
        try:
            index = next(
                i
                for i, old in enumerate(known)
                if not old.is_resolved and _same(old, conflict)
            )
        except StopIteration:
            raise ConflictResolutionError(
                f"{conflict.path} has no open conflict in '{account.display_name}'."
            ) from None
        if choice not in self.choices(conflict):
            raise ConflictResolutionError(
                f"This choice is not possible for {conflict.path}."
            )
        if self._state_of(account) in BUSY_STATES:
            raise ConflictResolutionError(
                f"'{account.display_name}' is synchronizing. Try again once the "
                "current run has finished."
            )
        try:
            self._resolver.resolve(account, conflict, choice)
        except OSError as error:
            raise ConflictResolutionError(
                f"{conflict.path} could not be resolved: {error}"
            ) from error
        done = known[index].resolved(choice, max(self._clock(), conflict.detected_at))
        known[index] = done
        self._save(account.id)
        self._on_changed(account.id)
        return done
