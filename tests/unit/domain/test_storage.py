"""StorageUsage rules."""

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import StorageUsage


def test_everything_is_optional() -> None:
    usage = StorageUsage()
    assert usage.total is None
    assert usage.used_fraction is None


@pytest.mark.parametrize(
    ("total", "used", "fraction"),
    [(100, 25, 0.25), (100, 150, 1.0), (0, 0, None), (None, 5, None)],
)
def test_used_fraction(
    total: int | None, used: int | None, fraction: float | None
) -> None:
    assert StorageUsage(total=total, used=used).used_fraction == fraction


@pytest.mark.parametrize("field", ["total", "used", "free", "trashed", "other"])
def test_rejects_negative_values(field: str) -> None:
    with pytest.raises(DomainValidationError, match=field):
        StorageUsage(**{field: -1})
