"""Each account's conflicts in a private JSON file (D32)."""

import json
import stat
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import AccountId, ConflictChoice, SyncConflict
from cloudsync_gui.infrastructure.persistence.conflicts import JsonConflictStore

ACCOUNT = AccountId("work")
FOUND = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
OPEN = SyncConflict(
    account_id=ACCOUNT,
    path=PurePosixPath("Docs/plan.txt"),
    detected_at=FOUND,
    local_copy=PurePosixPath("Docs/plan.txt.conflict1"),
)
RESOLVED = SyncConflict(
    account_id=ACCOUNT,
    path=PurePosixPath("a.txt"),
    detected_at=FOUND,
    local_copy=PurePosixPath("a-pc-safeBackup-0001.txt"),
    online_copy=PurePosixPath("a.txt"),
).resolved(ConflictChoice.KEEP_BOTH, datetime(2026, 12, 2, tzinfo=UTC))


def test_round_trip(tmp_path: Path) -> None:
    store = JsonConflictStore(tmp_path / "conflicts")
    assert store.load(ACCOUNT) == []
    store.save(ACCOUNT, [OPEN, RESOLVED])
    assert store.load(ACCOUNT) == [OPEN, RESOLVED]
    file = store.file(ACCOUNT)
    assert stat.S_IMODE(file.stat().st_mode) == 0o600
    assert stat.S_IMODE(file.parent.stat().st_mode) == 0o700


TIME = "2026-12-01T09:00:00+00:00"


def document(**conflict: object) -> str:
    return json.dumps({"version": 1, "conflicts": [conflict]})


@pytest.mark.parametrize(
    "text",
    [
        "not json",
        "[]",
        '{"version": 2, "conflicts": []}',
        document(path="/abs", detected_at=TIME),
        document(path="a", detected_at="2026-12-01T09:00:00"),  # no time zone
        document(path="a", detected_at=TIME, choice="maybe"),
        document(path="a", detected_at=TIME, choice="keep_both"),  # no time
    ],
)
def test_an_unreadable_file_is_set_aside(tmp_path: Path, text: str) -> None:
    store = JsonConflictStore(tmp_path)
    store.file(ACCOUNT).write_text(text)
    assert store.load(ACCOUNT) == []
    assert not store.file(ACCOUNT).exists()
    (aside,) = tmp_path.glob("work.json.unreadable-*")
    assert aside.read_text() == text


def test_unsafe_account_ids_are_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        JsonConflictStore(tmp_path).file(AccountId("../x"))


def test_the_folder_must_be_absolute() -> None:
    with pytest.raises(ValueError):
        JsonConflictStore(Path("relative"))
