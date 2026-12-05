"""State transitions of a synchronization."""

from datetime import UTC, datetime

import pytest

from cloudsync_gui.domain.errors import (
    DomainValidationError,
    InvalidStateTransitionError,
)
from cloudsync_gui.domain.models import AccountId, SyncState, SyncStatus
from cloudsync_gui.domain.models.sync_status import ALLOWED_TRANSITIONS

FINISHED_AT = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def status_in(state: SyncState) -> SyncStatus:
    """Build a valid status in ``state``."""
    message = "failure" if state is SyncState.ERROR else None
    return SyncStatus(account_id=AccountId("a1"), state=state, error_message=message)


def test_new_status_is_stopped_and_inactive() -> None:
    status = SyncStatus(account_id=AccountId("a1"))
    assert status.state is SyncState.STOPPED
    assert not status.is_active


def test_every_state_has_transition_rules() -> None:
    assert set(ALLOWED_TRANSITIONS) == set(SyncState)


def test_full_lifecycle() -> None:
    status = (
        SyncStatus(account_id=AccountId("a1"))
        .transition_to(SyncState.STARTING)
        .transition_to(SyncState.SYNCING)
        .finish_sync(FINISHED_AT)
        .transition_to(SyncState.STOPPING)
        .transition_to(SyncState.STOPPED)
    )
    assert status.state is SyncState.STOPPED
    assert status.last_sync_at == FINISHED_AT


@pytest.mark.parametrize(
    ("source", "target"),
    [
        (source, target)
        for source in SyncState
        for target in SyncState
        if target is not SyncState.ERROR
    ],
)
def test_transition_to_follows_the_table(source: SyncState, target: SyncState) -> None:
    status = status_in(source)
    if target in ALLOWED_TRANSITIONS[source]:
        assert status.transition_to(target).state is target
    else:
        with pytest.raises(InvalidStateTransitionError):
            status.transition_to(target)


def test_transition_to_error_requires_fail() -> None:
    with pytest.raises(InvalidStateTransitionError, match="fail"):
        status_in(SyncState.SYNCING).transition_to(SyncState.ERROR)


@pytest.mark.parametrize("source", [SyncState.STOPPED, SyncState.ERROR])
def test_fail_is_rejected_when_inactive(source: SyncState) -> None:
    with pytest.raises(InvalidStateTransitionError):
        status_in(source).fail("boom")


def test_fail_keeps_last_sync_and_recovery_clears_message() -> None:
    failed = status_in(SyncState.SYNCING).finish_sync(FINISHED_AT).fail("Network down")
    assert failed.state is SyncState.ERROR
    assert failed.error_message == "Network down"
    assert not failed.is_active

    recovered = failed.transition_to(SyncState.STARTING)
    assert recovered.error_message is None
    assert recovered.last_sync_at == FINISHED_AT


@pytest.mark.parametrize(
    "source", [state for state in SyncState if state is not SyncState.SYNCING]
)
def test_finish_sync_only_from_syncing(source: SyncState) -> None:
    with pytest.raises(InvalidStateTransitionError):
        status_in(source).finish_sync(FINISHED_AT)


def test_error_state_requires_message() -> None:
    with pytest.raises(DomainValidationError):
        SyncStatus(account_id=AccountId("a1"), state=SyncState.ERROR)


def test_fail_requires_non_empty_message() -> None:
    with pytest.raises(DomainValidationError):
        status_in(SyncState.SYNCING).fail("")


def test_message_only_in_error_state() -> None:
    with pytest.raises(DomainValidationError):
        SyncStatus(account_id=AccountId("a1"), error_message="stale")


def test_rejects_naive_datetime() -> None:
    with pytest.raises(DomainValidationError, match="timezone"):
        SyncStatus(account_id=AccountId("a1"), last_sync_at=datetime(2026, 1, 1))


@pytest.mark.parametrize(
    ("flag", "match"),
    [
        ("sign_in_required", "sign-in"),
        ("reconciliation_required", "reconciliation"),
        ("deletion_limit_exceeded", "deletion limit"),
        ("restart_pending", "started again"),
    ],
)
def test_error_only_flags(flag: str, match: str) -> None:
    for state in SyncState:
        if state is SyncState.ERROR:
            assert getattr(
                SyncStatus(
                    account_id=AccountId("a1"),
                    state=state,
                    error_message="failure",
                    **{flag: True},  # type: ignore[arg-type]
                ),
                flag,
            )
            continue
        with pytest.raises(DomainValidationError, match=match):
            SyncStatus(account_id=AccountId("a1"), state=state, **{flag: True})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("flag", "match"), [("offline", "offline"), ("rate_limited", "rate limited")]
)
def test_only_states_an_engine_reports_can_be_offline_or_slowed(
    flag: str, match: str
) -> None:
    """A running engine keeps trying by itself; a stopped one says nothing."""
    reported = {SyncState.STARTING, SyncState.IDLE, SyncState.SYNCING, SyncState.ERROR}
    for state in SyncState:
        message = "failure" if state is SyncState.ERROR else None
        if state in reported:
            status = SyncStatus(
                account_id=AccountId("a1"),
                state=state,
                error_message=message,
                **{flag: True},  # type: ignore[arg-type]
            )
            assert getattr(status, flag)
            continue
        with pytest.raises(DomainValidationError, match=match):
            SyncStatus(account_id=AccountId("a1"), state=state, **{flag: True})  # type: ignore[arg-type]
