"""The selection as rclone filter rules (D29)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import AccountId, SelectiveSync
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    is_reconciled,
    mark_reconciled,
    reconciled_with_other_folders,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.google_drive.filters import (
    HEADER,
    escape_glob,
    filters_signature,
    rclone_filters,
)


def test_only_some_folders() -> None:
    filters = rclone_filters(
        SelectiveSync.only(["Work", "Photos [2023]/Best"], ["Work/Old"])
    )
    assert filters == HEADER + (
        "+ /.cloudsync-check\n"
        "- /Work/Old/**\n"
        "+ /Photos \\[2023\\]/Best/**\n"
        "+ /Work/**\n"
        "- **\n"
    )


def test_everything_except() -> None:
    assert rclone_filters(SelectiveSync.everything_except("Music", "a*b")) == HEADER + (
        "+ /.cloudsync-check\n- /Music/**\n- /a\\*b/**\n"
    )


def test_everything_has_no_filters() -> None:
    assert rclone_filters(SelectiveSync()) is None
    assert filters_signature(None) is None


@pytest.mark.parametrize(
    ("name", "escaped"),
    [
        ("plain name", "plain name"),
        ("[2023]", "\\[2023\\]"),
        ("a*b?c", "a\\*b\\?c"),
        ("x{y}", "x\\{y\\}"),
        ("back\\slash", "back\\\\slash"),
        ("#hash !bang", "#hash !bang"),
    ],
)
def test_names_match_only_themselves(name: str, escaped: str) -> None:
    assert escape_glob(name) == escaped


def test_signatures_tell_rules_apart() -> None:
    first = filters_signature(rclone_filters(SelectiveSync.only(["A"])))
    second = filters_signature(rclone_filters(SelectiveSync.only(["B"])))
    assert first is not None and second is not None and first != second


def test_the_file_and_bisyncs_checksum(tmp_path: Path) -> None:
    store = RcloneConfigStore(tmp_path / "c", tmp_path / "s", tmp_path / "k")
    account = AccountId("work")
    path = store.write_filters(account, "+ /A/**\n- **\n")
    assert path == tmp_path / "s" / "work" / "filters.txt"
    assert path.read_text() == "+ /A/**\n- **\n"
    assert oct(path.stat().st_mode & 0o777) == "0o600"
    checksum = path.with_name("filters.txt.md5")
    checksum.write_text("written by bisync")
    mtime = path.stat().st_mtime_ns
    assert store.write_filters(account, "+ /A/**\n- **\n") == path
    assert path.stat().st_mtime_ns == mtime  # unchanged rules: not rewritten
    assert store.write_filters(account, None) is None
    assert not path.exists() and not checksum.exists()


def test_a_reconciliation_for_other_folders_is_told_apart(tmp_path: Path) -> None:
    local, remote = tmp_path / "Drive", "gdrive:/"
    mark_reconciled(tmp_path, local, remote, "me", datetime.now(UTC), "rules-1")
    assert is_reconciled(tmp_path, local, remote, "me", "rules-1")
    assert not reconciled_with_other_folders(tmp_path, local, remote, "me", "rules-1")
    assert not is_reconciled(tmp_path, local, remote, "me", "rules-2")
    assert reconciled_with_other_folders(tmp_path, local, remote, "me", "rules-2")
    assert reconciled_with_other_folders(tmp_path, local, remote, "me", None)
    # Another sign-in or folder is not "other folders": a new reconciliation
    # for that reason is explained differently.
    assert not reconciled_with_other_folders(tmp_path, local, remote, "you", "x")
    assert not reconciled_with_other_folders(tmp_path, tmp_path, remote, "me", "x")
