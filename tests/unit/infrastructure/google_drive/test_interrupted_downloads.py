"""Unfinished downloads left by an rclone that was killed (D36).

rclone v1.76.0 downloads into ``<name>.<8 hex>.partial`` and renames it at
the end; killed, it leaves that file, and a later two-way run uploads it
(checked with the real rclone, see the integration test). The provider
notes each run and, after one that did not end by itself, moves those files
aside before anything else runs.
"""

import json
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import CloudAccount, SyncDirection, SyncState
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.google_drive import DriveScope
from cloudsync_gui.infrastructure.providers.google_drive.interruptions import (
    RUN_MARKER_NAME,
    InterruptedRun,
    ended_by_itself,
    interrupted_run,
    mark_run_ended,
    mark_run_started,
    set_aside_partials,
)
from tests.unit.infrastructure.google_drive.test_download import OK
from tests.unit.infrastructure.google_drive.test_provider import Harness
from tests.unit.infrastructure.google_drive.test_two_way import reconciled

# Names written by rclone v1.76.0 in the integration test's runs.
PARTIAL = "big.bin.3bedfa7b.partial"
NESTED_PARTIAL = "big.bin.8531db48.partial.57557e4f.partial"
CRASHED = ProcessResult(exit_status=ExitStatus.CRASHED)
KILLED_AFTER_STOP = ProcessResult(exit_status=ExitStatus.STOPPED)
STOPPED_CLEANLY = ProcessResult(exit_status=ExitStatus.STOPPED, exit_code=0)
FAILED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1)
NEVER_STARTED = ProcessResult(exit_status=ExitStatus.FAILED_TO_START)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def state_dir(harness: Harness, account: CloudAccount) -> Path:
    return harness.store.config_file(account.id).parent


def marker(harness: Harness, account: CloudAccount) -> Path:
    return state_dir(harness, account) / RUN_MARKER_NAME


def local(harness: Harness) -> Path:
    return harness.root / "GoogleDrive"


def killed_run(harness: Harness, account: CloudAccount) -> None:
    """A run that rclone did not finish: it leaves its partial download."""
    harness.provider.sync_now(account)
    (local(harness) / "Docs").mkdir(exist_ok=True)
    (local(harness) / "Docs" / PARTIAL).write_bytes(b"half")
    harness.runner.last.finish(CRASHED)


# --- the pieces -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("result", "by_itself"),
    [
        (OK, True),
        (FAILED, True),
        (STOPPED_CLEANLY, True),
        (NEVER_STARTED, True),
        (CRASHED, False),
        (KILLED_AFTER_STOP, False),
    ],
)
def test_which_ends_clean_up_after_themselves(
    result: ProcessResult, by_itself: bool
) -> None:
    assert ended_by_itself(result) is by_itself


def test_the_note_records_the_folder(tmp_path: Path) -> None:
    assert interrupted_run(tmp_path) is None
    mark_run_started(tmp_path, tmp_path / "Drive")
    assert interrupted_run(tmp_path) == InterruptedRun(tmp_path / "Drive")
    assert (tmp_path / RUN_MARKER_NAME).stat().st_mode & 0o777 == 0o600
    mark_run_ended(tmp_path)
    assert interrupted_run(tmp_path) is None
    mark_run_ended(tmp_path)  # twice is fine


@pytest.mark.parametrize("text", ["not json", "[]", '{"local_folder": 3}', "{}"])
def test_an_unreadable_note_is_still_an_interruption(tmp_path: Path, text: str) -> None:
    (tmp_path / RUN_MARKER_NAME).write_text(text)
    assert interrupted_run(tmp_path) == InterruptedRun(None)


def test_a_note_that_cannot_be_read_is_still_an_interruption(tmp_path: Path) -> None:
    (tmp_path / RUN_MARKER_NAME).mkdir()  # reading it fails
    assert interrupted_run(tmp_path) == InterruptedRun(None)


def test_only_rclones_partial_files_are_moved(tmp_path: Path) -> None:
    folder, backup = tmp_path / "Drive", tmp_path / "backup"
    (folder / "a" / "b").mkdir(parents=True)
    names = {
        PARTIAL: "moved",
        NESTED_PARTIAL: "moved",
        "a/b/report.pdf.0123abcd.partial": "moved",
        "notes.partial": "kept",
        "x.ABCDEF12.partial": "kept",  # rclone writes lowercase hex
        "x.0123abc.partial": "kept",  # seven digits
        "x.0123abcd.partial.txt": "kept",
        "report.pdf": "kept",
    }
    for name in names:
        (folder / name).write_text(name)

    moved = set_aside_partials(folder, backup)

    assert sorted(moved) == sorted(
        backup / name for name, fate in names.items() if fate == "moved"
    )
    for name, fate in names.items():
        assert (folder / name).exists() is (fate == "kept")
        if fate == "moved":
            assert (backup / name).read_text() == name  # moved, not deleted


def test_links_are_neither_followed_nor_moved(tmp_path: Path) -> None:
    folder, outside = tmp_path / "Drive", tmp_path / "outside"
    folder.mkdir()
    outside.mkdir()
    (outside / PARTIAL).write_text("not ours")
    (folder / "linked").symlink_to(outside)
    (folder / NESTED_PARTIAL).symlink_to(outside / PARTIAL)

    assert set_aside_partials(folder, tmp_path / "backup") == []
    assert (outside / PARTIAL).exists()


# --- the provider -----------------------------------------------------------------


def test_a_run_is_noted_while_rclone_works(harness: Harness) -> None:
    account = reconciled(harness)
    harness.provider.sync_now(account)
    assert interrupted_run(state_dir(harness, account)) == InterruptedRun(
        local(harness)
    )
    harness.runner.last.finish(OK)
    assert not marker(harness, account).exists()


@pytest.mark.parametrize("result", [CRASHED, KILLED_AFTER_STOP])
def test_a_killed_run_stays_noted(harness: Harness, result: ProcessResult) -> None:
    account = reconciled(harness)
    harness.provider.sync_now(account)
    if result is KILLED_AFTER_STOP:
        harness.provider.stop_sync(account)
    harness.runner.last.finish(result)
    assert marker(harness, account).exists()


def test_the_next_run_moves_the_partial_files_first(harness: Harness) -> None:
    account = reconciled(harness)
    killed_run(harness, account)

    harness.provider.sync_now(account)

    assert not (local(harness) / "Docs" / PARTIAL).exists()
    (moved,) = harness.backup_root.rglob(PARTIAL)
    assert moved.relative_to(moved.parents[1]) == Path("Docs") / PARTIAL
    assert moved.read_bytes() == b"half"
    assert len(harness.runner.runs) == 2  # then the run starts
    harness.runner.last.finish(OK)
    status = harness.provider.get_status(account)
    assert status.state is SyncState.STOPPED
    assert "1 unfinished download(s)" in (status.warning_message or "")
    assert str(moved.parents[1]) in (status.warning_message or "")
    # Said once: the run after that has nothing to report.
    harness.provider.sync_now(account)
    harness.runner.last.finish(OK)
    assert harness.provider.get_status(account).warning_message is None


@pytest.mark.parametrize(
    "direction", [SyncDirection.DOWNLOAD_ONLY, SyncDirection.UPLOAD_ONLY]
)
def test_one_way_runs_are_cleaned_up_too(
    harness: Harness, direction: SyncDirection
) -> None:
    """A partial download left behind would be uploaded by an upload-only
    run, and stays as clutter for a download-only one."""
    account = harness.account(direction)
    harness.sign_in(
        account,
        DriveScope.READ_ONLY
        if direction is SyncDirection.DOWNLOAD_ONLY
        else DriveScope.FULL,
    )
    local(harness).mkdir()
    killed_run(harness, account)
    harness.provider.sync_now(account)
    assert not any(local(harness).rglob("*.partial"))
    assert len(list(harness.backup_root.rglob(PARTIAL))) == 1


def test_the_preview_sees_the_folder_without_them(harness: Harness) -> None:
    account = reconciled(harness)
    killed_run(harness, account)
    harness.provider.preview(account, lambda _: None)
    assert not (local(harness) / "Docs" / PARTIAL).exists()
    # Done with: a later run does not search the folder again.
    assert not marker(harness, account).exists()


def test_nothing_is_touched_without_an_interrupted_run(harness: Harness) -> None:
    """A file named like a partial download, without a killed run: the
    user's own, or one of another program's."""
    account = reconciled(harness)
    (local(harness) / PARTIAL).write_text("the user's")
    harness.provider.sync_now(account)
    assert (local(harness) / PARTIAL).read_text() == "the user's"


def test_a_folder_changed_since_is_left_alone(harness: Harness) -> None:
    account = reconciled(harness)
    elsewhere = harness.root / "Elsewhere"
    elsewhere.mkdir()
    (elsewhere / PARTIAL).write_text("not this folder's")
    mark_run_started(state_dir(harness, account), elsewhere)
    (local(harness) / PARTIAL).write_text("unrelated")

    harness.provider.sync_now(account)

    assert (local(harness) / PARTIAL).exists()
    assert (elsewhere / PARTIAL).exists()
    # Forgotten, so it is not checked again at every run.
    assert interrupted_run(state_dir(harness, account)) == InterruptedRun(
        local(harness)
    )


def test_while_another_rclone_may_run_nothing_is_moved(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = reconciled(harness)
    killed_run(harness, account)

    def unreadable() -> list[object]:
        raise PermissionError("/proc")

    monkeypatch.setattr(harness.provider, "_find_processes", unreadable)
    harness.provider.sync_now(account)

    assert (local(harness) / "Docs" / PARTIAL).exists()
    assert json.loads(marker(harness, account).read_text())["local_folder"]


def test_a_partial_file_that_cannot_be_moved_stops_the_run(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = reconciled(harness)
    killed_run(harness, account)

    def refuse(folder: Path, backup: Path) -> list[Path]:
        raise PermissionError(13, "Permission denied", str(folder))

    monkeypatch.setattr(
        "cloudsync_gui.infrastructure.providers.google_drive.provider."
        "set_aside_partials",
        refuse,
    )
    harness.provider.sync_now(account)

    status = harness.provider.get_status(account)
    assert status.state is SyncState.ERROR
    assert "could not be moved away" in (status.error_message or "")
    assert len(harness.runner.runs) == 1  # nothing uploaded them
    assert marker(harness, account).exists()  # tried again next time
