"""Finding files in a folder, and remembering it across restarts."""

import json
import os
import stat
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.infrastructure.folders import holds_files
from cloudsync_gui.infrastructure.persistence.folder_history import (
    JsonFolderHistory,
)

WORK = AccountId("google-work")


def test_an_empty_folder_and_empty_subfolders_hold_no_files(tmp_path: Path) -> None:
    assert not holds_files(tmp_path)
    (tmp_path / "a" / "b" / "c").mkdir(parents=True)
    assert not holds_files(tmp_path)


def test_a_file_deep_inside_is_found(tmp_path: Path) -> None:
    (tmp_path / "a" / "b").mkdir(parents=True)
    (tmp_path / "a" / "b" / "x.txt").write_text("x")
    assert holds_files(tmp_path)


def test_a_symbolic_link_counts_and_is_not_followed(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "full").mkdir(parents=True)
    (elsewhere / "full" / "x.txt").write_text("x")
    folder = tmp_path / "Drive"
    folder.mkdir()
    (folder / "link").symlink_to(elsewhere / "full")
    assert holds_files(folder)


def test_a_link_to_an_empty_folder_still_counts(tmp_path: Path) -> None:
    """The link itself is the user's entry; what it points to is not looked at."""
    (tmp_path / "empty").mkdir()
    folder = tmp_path / "Drive"
    folder.mkdir()
    (folder / "link").symlink_to(tmp_path / "empty")
    assert holds_files(folder)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_an_unreadable_subfolder_never_looks_empty(tmp_path: Path) -> None:
    closed = tmp_path / "closed"
    closed.mkdir()
    closed.chmod(0)
    try:
        assert holds_files(tmp_path)
    finally:
        closed.chmod(0o700)


def test_remembered_across_restarts_privately(tmp_path: Path) -> None:
    path = tmp_path / "state" / "cloudsync-gui" / "folders-with-files.json"
    JsonFolderHistory(path).remember(WORK, has_files=True)
    assert JsonFolderHistory(path).had_files(WORK)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert json.loads(path.read_text()) == [WORK]

    JsonFolderHistory(path).remember(WORK, has_files=False)
    assert not JsonFolderHistory(path).had_files(WORK)


@pytest.mark.parametrize(
    "content", ["not json", '{"google-work": 1}', '"google-work"', "[1, 2]"]
)
def test_an_unreadable_file_disables_the_warning_only(
    tmp_path: Path, content: str
) -> None:
    path = tmp_path / "history.json"
    path.write_text(content)
    assert not JsonFolderHistory(path).had_files(WORK)


def test_a_file_that_cannot_be_written_is_logged_not_raised(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where a folder should be")
    JsonFolderHistory(blocker / "history.json").remember(WORK, has_files=True)
    assert "Could not save" in caplog.text
