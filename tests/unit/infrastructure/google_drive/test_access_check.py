"""The two-way check file: its marker, its creation and bisync's reports."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.folders import holds_files
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    ACCESS_CHECK_FILE,
    RECONCILED_MARKER,
    access_check_ready,
    ensure_access_check_file,
    mark_access_check_ready,
    mark_reconciled,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    AccessFailure,
    access_failure,
)

T = "2026/11/28 23:00:00 "


@pytest.mark.parametrize(
    ("line", "failure"),
    [
        (
            "ERROR : Access test failed: "
            "Path1 count 1, Path2 count 0 - .cloudsync-check",
            AccessFailure(found_locally=True, found_online=False),
        ),
        (
            "ERROR : Access test failed: "
            "Path1 count 0, Path2 count 3 - .cloudsync-check",
            AccessFailure(found_locally=False, found_online=True),
        ),
        (
            "ERROR : Empty current Path2 listing. Cannot sync to an empty directory: x",
            AccessFailure(found_locally=True, found_online=False, side_empty=True),
        ),
        (
            "ERROR : Empty current Path1 listing. Cannot sync to an empty directory: x",
            AccessFailure(found_locally=False, found_online=True, side_empty=True),
        ),
        ("ERROR : Bisync critical error: check file check failed", None),
    ],
)
def test_reports(line: str, failure: AccessFailure | None) -> None:
    assert access_failure(T + line) == failure


def test_a_merge_records_the_check_file(tmp_path: Path) -> None:
    mark_reconciled(tmp_path, Path("/l"), "gdrive:/", "s", datetime.now(UTC))
    assert access_check_ready(tmp_path)


def test_older_merges_get_it_recorded_later(tmp_path: Path) -> None:
    marker = tmp_path / RECONCILED_MARKER
    marker.write_text(json.dumps({"local": "/l", "remote": "gdrive:/", "sign_in": "s"}))
    assert not access_check_ready(tmp_path)
    mark_access_check_ready(tmp_path)
    assert access_check_ready(tmp_path)
    assert json.loads(marker.read_text())["local"] == "/l"  # the rest is kept


@pytest.mark.parametrize("content", ["damaged", "[1]", '{"access_check": "yes"}'])
def test_a_damaged_marker_never_counts(tmp_path: Path, content: str) -> None:
    (tmp_path / RECONCILED_MARKER).write_text(content)
    assert not access_check_ready(tmp_path)


def test_recording_needs_a_merge(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        mark_access_check_ready(tmp_path)


def test_the_file_is_created_once_and_never_changed(tmp_path: Path) -> None:
    assert ensure_access_check_file(tmp_path)
    assert "do not delete" in (tmp_path / ACCESS_CHECK_FILE).read_text()
    (tmp_path / ACCESS_CHECK_FILE).write_text("the other side's copy")
    assert not ensure_access_check_file(tmp_path)
    assert (tmp_path / ACCESS_CHECK_FILE).read_text() == "the other side's copy"


def test_the_check_file_alone_does_not_make_a_folder_look_used(
    tmp_path: Path,
) -> None:
    ignored = frozenset({ACCESS_CHECK_FILE})
    ensure_access_check_file(tmp_path)
    assert not holds_files(tmp_path, ignored=ignored)
    assert holds_files(tmp_path)  # unless told otherwise
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / ACCESS_CHECK_FILE).write_text("a user's file of that name")
    assert holds_files(tmp_path, ignored=ignored)  # only the top level is ignored
