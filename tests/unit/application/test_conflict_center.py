"""Collecting conflicts and carrying out decisions (FR-08, D32)."""

from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath

import pytest

from cloudsync_gui.application.conflicts import ConflictCenter
from cloudsync_gui.application.errors import ConflictResolutionError
from cloudsync_gui.domain.contracts import ConflictResolver, ConflictStore
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ConflictChoice,
    SyncConflict,
    SyncState,
)

FOUND = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
NOW = FOUND + timedelta(hours=1)
BOTH = ConflictChoice.KEEP_BOTH


class MemoryStore(ConflictStore):
    def __init__(self) -> None:
        self.saved: dict[AccountId, list[SyncConflict]] = {}
        self.fail = False

    def load(self, account_id: AccountId) -> list[SyncConflict]:
        return list(self.saved.get(account_id, []))

    def save(self, account_id: AccountId, conflicts: list[SyncConflict]) -> None:
        if self.fail:
            raise OSError("disk full")
        self.saved[account_id] = list(conflicts)


class FakeResolver(ConflictResolver):
    def __init__(self) -> None:
        self.done: list[tuple[AccountId, PurePosixPath, ConflictChoice]] = []
        self.error: OSError | None = None

    def supports(self, choice: ConflictChoice) -> bool:
        return choice is not ConflictChoice.KEEP_ONLINE

    def can_resolve(self, conflict: SyncConflict, choice: ConflictChoice) -> bool:
        return conflict.local_copy is not None

    def resolve(
        self, account: CloudAccount, conflict: SyncConflict, choice: ConflictChoice
    ) -> None:
        if self.error is not None:
            raise self.error
        self.done.append((account.id, conflict.path, choice))


def conflict(
    account: CloudAccount, path: str = "plan.txt", local: str | None = "plan.txt.c1"
) -> SyncConflict:
    return SyncConflict(
        account_id=account.id,
        path=PurePosixPath(path),
        detected_at=FOUND,
        local_copy=None if local is None else PurePosixPath(local),
        online_copy=PurePosixPath(f"{path}.c2"),
    )


class Setup:
    def __init__(self, state: SyncState = SyncState.IDLE) -> None:
        self.store = MemoryStore()
        self.resolver = FakeResolver()
        self.changed: list[AccountId] = []
        self.state = state
        self.center = ConflictCenter(
            self.store,
            self.resolver,
            state_of=lambda _: self.state,
            clock=lambda: NOW,
            on_changed=self.changed.append,
        )


def test_reported_conflicts_are_kept_once(google_account: CloudAccount) -> None:
    setup = Setup()
    first = conflict(google_account)
    setup.center.record([first])
    setup.center.record([first, conflict(google_account, "b.txt")])
    assert [c.path.name for c in setup.center.open_conflicts(google_account.id)] == [
        "plan.txt",
        "b.txt",
    ]
    assert setup.changed == [google_account.id, google_account.id]
    assert len(setup.store.saved[google_account.id]) == 2


def test_saved_conflicts_are_loaded(google_account: CloudAccount) -> None:
    setup = Setup()
    setup.store.saved[google_account.id] = [conflict(google_account)]
    assert setup.center.open_conflicts(google_account.id) == (conflict(google_account),)


def test_resolving_records_the_decision(google_account: CloudAccount) -> None:
    setup = Setup()
    open_one = conflict(google_account)
    setup.center.record([open_one])
    done = setup.center.resolve(google_account, open_one, BOTH)
    assert done.choice is BOTH and done.resolved_at == NOW
    assert setup.resolver.done == [(google_account.id, open_one.path, BOTH)]
    assert setup.center.open_conflicts(google_account.id) == ()
    assert setup.center.history(google_account.id) == (done,)
    assert setup.store.saved[google_account.id] == [done]
    # The same report later is a new conflict: the file changed again.
    setup.center.record([open_one])
    assert setup.center.open_conflicts(google_account.id) == (open_one,)


def test_choices_come_from_the_resolver(google_account: CloudAccount) -> None:
    center = Setup().center
    assert center.choices(conflict(google_account)) == (
        ConflictChoice.KEEP_LOCAL,
        BOTH,
    )
    assert center.choices(conflict(google_account, local=None)) == ()


def test_impossible_choices_are_refused(google_account: CloudAccount) -> None:
    setup = Setup()
    open_one = conflict(google_account)
    setup.center.record([open_one])
    with pytest.raises(ConflictResolutionError):
        setup.center.resolve(google_account, open_one, ConflictChoice.KEEP_ONLINE)
    assert setup.resolver.done == []


def test_unknown_conflicts_are_refused(google_account: CloudAccount) -> None:
    setup = Setup()
    with pytest.raises(ConflictResolutionError, match="no open conflict"):
        setup.center.resolve(google_account, conflict(google_account), BOTH)


@pytest.mark.parametrize(
    "state", [SyncState.STARTING, SyncState.SYNCING, SyncState.STOPPING]
)
def test_nothing_moves_while_the_engine_works(
    google_account: CloudAccount, state: SyncState
) -> None:
    setup = Setup(state)
    open_one = conflict(google_account)
    setup.center.record([open_one])
    with pytest.raises(ConflictResolutionError, match="is synchronizing"):
        setup.center.resolve(google_account, open_one, BOTH)
    assert setup.resolver.done == []
    assert setup.center.open_conflicts(google_account.id) == (open_one,)


def test_a_failed_resolution_stays_open(google_account: CloudAccount) -> None:
    setup = Setup()
    open_one = conflict(google_account)
    setup.center.record([open_one])
    setup.resolver.error = FileExistsError("plan.txt already exists")
    with pytest.raises(ConflictResolutionError, match="already exists"):
        setup.center.resolve(google_account, open_one, BOTH)
    assert setup.center.open_conflicts(google_account.id) == (open_one,)


def test_a_failed_save_keeps_them_in_memory(google_account: CloudAccount) -> None:
    setup = Setup()
    setup.store.fail = True
    setup.center.record([conflict(google_account)])
    assert len(setup.center.open_conflicts(google_account.id)) == 1
