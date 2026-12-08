"""ActivityEvent rules, and the repository contracts of the domain."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from cloudsync_gui.domain.contracts.activity_repository import ActivityRepository
from cloudsync_gui.domain.contracts.settings_repository import SettingsRepository
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import AccountId, ProviderType
from cloudsync_gui.domain.models.activity import ActivityEvent

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def event(
    occurred_at: datetime = NOW, kind: str = "sync", message: str = "Done"
) -> ActivityEvent:
    return ActivityEvent(
        occurred_at=occurred_at,
        account_id=AccountId("a1"),
        provider=ProviderType.ONEDRIVE,
        kind=kind,
        message=message,
    )


def test_an_event_keeps_what_happened() -> None:
    recorded = event()
    assert (recorded.occurred_at, recorded.kind, recorded.message) == (
        NOW,
        "sync",
        "Done",
    )


def test_any_time_zone_is_a_point_in_time() -> None:
    bucharest = timezone(timedelta(hours=2))
    assert event(NOW.astimezone(bucharest)).occurred_at == NOW


def test_a_time_without_a_zone_is_rejected() -> None:
    with pytest.raises(DomainValidationError, match="timezone"):
        event(NOW.replace(tzinfo=None))


@pytest.mark.parametrize(
    ("kind", "message"), [("", "Done"), (" ", "Done"), ("sync", "\n")]
)
def test_kind_and_message_cannot_be_blank(kind: str, message: str) -> None:
    with pytest.raises(DomainValidationError, match="empty"):
        event(kind=kind, message=message)


def test_events_are_immutable() -> None:
    with pytest.raises(AttributeError):
        event().message = "changed"  # type: ignore[misc]


def test_repositories_must_implement_the_whole_contract() -> None:
    assert ActivityRepository.__abstractmethods__ == {
        "append",
        "recent",
        "last_completed",
    }
    assert SettingsRepository.__abstractmethods__ == {"load", "save"}
    with pytest.raises(TypeError, match="abstract"):
        ActivityRepository()  # type: ignore[abstract]
    with pytest.raises(TypeError, match="abstract"):
        SettingsRepository()  # type: ignore[abstract]
