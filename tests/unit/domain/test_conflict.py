"""Conflicts record only known copies and completed user decisions."""

from dataclasses import FrozenInstanceError, replace
from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import AccountId, ConflictChoice, SyncConflict

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def conflict() -> SyncConflict:
    return SyncConflict(
        account_id=AccountId("work"), path=PurePosixPath("docs/a.txt"), detected_at=NOW
    )


def test_new_conflict_does_not_assume_copies_were_preserved() -> None:
    item = conflict()
    assert item.local_copy is None and item.online_copy is None
    assert not item.is_resolved
    assert item.choice is None and item.resolved_at is None
    with pytest.raises(FrozenInstanceError):
        item.path = PurePosixPath("other")  # type: ignore[misc]


def test_known_versions_and_completed_resolution_are_kept() -> None:
    item = replace(
        conflict(),
        local_copy=PurePosixPath("docs/a.conflict1.txt"),
        online_copy=PurePosixPath("docs/a.conflict2.txt"),
    )
    result = item.resolved(ConflictChoice.KEEP_BOTH, NOW + timedelta(seconds=1))
    assert not item.is_resolved
    assert result.is_resolved and result.choice is ConflictChoice.KEEP_BOTH
    assert (
        result.local_copy == item.local_copy and result.online_copy == item.online_copy
    )
    with pytest.raises(DomainValidationError, match="already resolved"):
        result.resolved(ConflictChoice.KEEP_LOCAL, NOW + timedelta(seconds=2))


@pytest.mark.parametrize(
    "path", [PurePosixPath("."), PurePosixPath("/etc/file"), PurePosixPath("a/../b")]
)
@pytest.mark.parametrize("field", ["path", "local_copy", "online_copy"])
def test_paths_cannot_escape_or_name_the_root(field: str, path: PurePosixPath) -> None:
    with pytest.raises(DomainValidationError):
        if field == "path":
            replace(conflict(), path=path)
        elif field == "local_copy":
            replace(conflict(), local_copy=path)
        else:
            replace(conflict(), online_copy=path)


def test_resolution_requires_choice_and_valid_timestamp() -> None:
    with pytest.raises(DomainValidationError):
        replace(conflict(), choice=ConflictChoice.KEEP_LOCAL)
    with pytest.raises(DomainValidationError):
        replace(conflict(), resolved_at=NOW)
    with pytest.raises(DomainValidationError):
        conflict().resolved(ConflictChoice.KEEP_ONLINE, NOW - timedelta(seconds=1))
    with pytest.raises(DomainValidationError):
        conflict().resolved(ConflictChoice.KEEP_ONLINE, datetime(2026, 12, 1))


def test_account_and_detection_time_are_validated() -> None:
    with pytest.raises(DomainValidationError):
        replace(conflict(), account_id=AccountId("../other"))
    with pytest.raises(DomainValidationError):
        replace(conflict(), detected_at=datetime(2026, 12, 1))


def test_a_choice_must_be_one_the_user_can_make() -> None:
    with pytest.raises(DomainValidationError, match="choice"):
        replace(conflict(), choice="local", resolved_at=NOW)  # type: ignore[arg-type]
    with pytest.raises(DomainValidationError, match="choice"):
        conflict().resolved("local", NOW)  # type: ignore[arg-type]
