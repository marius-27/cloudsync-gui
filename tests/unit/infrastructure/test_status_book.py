"""The status bookkeeping shared by the provider adapters."""

import pytest

from cloudsync_gui.domain.models import AccountId, SyncState, SyncStatus
from cloudsync_gui.infrastructure.providers.statuses import StatusBook

ACCOUNT = AccountId("a1")


def test_unknown_account_is_stopped_but_not_found() -> None:
    book = StatusBook()
    assert book.get(ACCOUNT) == SyncStatus(account_id=ACCOUNT)
    assert book.find(ACCOUNT) is None


def test_set_records_and_announces_changes_only() -> None:
    heard: list[SyncStatus] = []
    book = StatusBook(heard.append)
    starting = SyncStatus(account_id=ACCOUNT).transition_to(SyncState.STARTING)

    book.set(starting)
    book.set(starting)

    assert book.get(ACCOUNT) == starting
    assert book.find(ACCOUNT) == starting
    assert heard == [starting]


def test_fail_moves_a_known_account_into_error() -> None:
    heard: list[SyncStatus] = []
    book = StatusBook(heard.append)
    book.set(SyncStatus(account_id=ACCOUNT).transition_to(SyncState.STARTING))

    book.fail(ACCOUNT, "Signed out", sign_in_required=True)

    status = book.get(ACCOUNT)
    assert status.state is SyncState.ERROR
    assert status.error_message == "Signed out"
    assert status.sign_in_required
    assert heard[-1] == status


def test_fail_needs_an_earlier_status() -> None:
    with pytest.raises(KeyError):
        StatusBook().fail(ACCOUNT, "nothing started")


def test_accounts_are_kept_apart() -> None:
    book = StatusBook()
    other = AccountId("a2")
    book.set(SyncStatus(account_id=ACCOUNT).transition_to(SyncState.STARTING))
    assert book.get(other).state is SyncState.STOPPED
