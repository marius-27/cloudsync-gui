"""StorageUsage rules."""

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import LocalUsage, StorageUsage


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


def test_local_usage_keeps_the_folder_and_its_disk() -> None:
    usage = LocalUsage(used=10, files=2, free=0, total=100)
    assert (usage.used, usage.files, usage.free, usage.total) == (10, 2, 0, 100)


@pytest.mark.parametrize("field", ["used", "files", "free", "total"])
@pytest.mark.parametrize("value", [-1, True, 1.5, None])
def test_local_usage_rejects_what_is_not_a_size(field: str, value: object) -> None:
    sizes: dict[str, object] = {"used": 0, "files": 0, "free": 0, "total": 0}
    sizes[field] = value
    with pytest.raises(DomainValidationError, match=field):
        LocalUsage(**sizes)  # type: ignore[arg-type]
