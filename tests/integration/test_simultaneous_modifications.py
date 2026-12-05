"""Files changed on both sides at once, end to end (stage 15, FR-08).

Google Drive runs are real rclone bisync runs (the download tests' stand-in:
the ``gdrive`` remote is a local folder playing the part of Drive). The
conflicts they report go through the application's ConflictCenter, are
saved, decided on, and carried to both sides by the next run. The OneDrive
client cannot run without an account, so its runs are simulated with the
exact message the client v2.5.12 prints, over real files.
"""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.conflicts import ConflictCenter
from cloudsync_gui.application.errors import ConflictResolutionError
from cloudsync_gui.domain.models import (
    CloudAccount,
    ConflictChoice,
    ConflictPolicy,
    SyncConflict,
    SyncState,
)
from cloudsync_gui.infrastructure.conflict_files import LocalConflictResolver
from cloudsync_gui.infrastructure.persistence.conflicts import JsonConflictStore
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from tests.integration.test_google_drive_download import Setup, pytestmark
from tests.integration.test_google_drive_two_way import edit, reconciled
from tests.integration.test_qt_process_runner import wait_until
from tests.unit.infrastructure.onedrive.test_provider import Harness as OneDrive

__all__ = ["pytestmark"]

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def center_for(tmp_path: Path, backups: Path, state_of: object) -> ConflictCenter:
    return ConflictCenter(
        JsonConflictStore(tmp_path / "state" / "conflicts"),
        LocalConflictResolver(backups, clock=lambda: NOW),
        state_of=state_of,  # type: ignore[arg-type]
        clock=lambda: NOW,
    )


class Drive:
    """A reconciled two-way Google Drive account, wired to a ConflictCenter."""

    def __init__(self, tmp_path: Path, policy: ConflictPolicy = ConflictPolicy.ASK):
        self.setup: Setup = reconciled(tmp_path)
        self.setup.account = replace(
            self.setup.account,
            sync_target=replace(self.setup.account.sync_target, conflict_policy=policy),
        )
        self.center = center_for(
            tmp_path,
            self.setup.backups,
            lambda account: self.setup.provider.get_status(account).state,
        )
        self.setup.provider._on_conflicts = self.center.record

    @property
    def account(self) -> CloudAccount:
        return self.setup.account

    def run(self) -> None:
        self.setup.run()
        status = self.setup.status()
        assert status.state is SyncState.STOPPED, status.error_message

    def open(self) -> tuple[SyncConflict, ...]:
        return self.center.open_conflicts(self.account.id)

    def both_sides(self, name_start: str = "plan") -> list[dict[str, str]]:
        return [
            {
                p.name: p.read_text()
                for p in sorted(side.iterdir())
                if p.name.startswith(name_start)
            }
            for side in (self.setup.local, self.setup.remote)
        ]


def change_both(drive: Drive, name: str = "plan.txt") -> None:
    edit(drive.setup.local / name, "edited here", "2026-11-27T10:00:00")
    edit(drive.setup.remote / name, "edited online", "2026-11-27T10:05:00")


def test_keep_this_computers_version(qapp: QCoreApplication, tmp_path: Path) -> None:
    drive = Drive(tmp_path)
    change_both(drive)
    drive.run()

    (found,) = drive.open()
    assert (found.path, found.local_copy, found.online_copy) == (
        PurePosixPath("plan.txt"),
        PurePosixPath("plan.txt.conflict1"),
        PurePosixPath("plan.txt.conflict2"),
    )
    drive.center.resolve(drive.account, found, ConflictChoice.KEEP_LOCAL)
    drive.run()

    assert drive.both_sides() == [{"plan.txt": "edited here"}] * 2
    assert drive.setup.backed_up() == {"plan.txt.conflict2": "edited online"}
    assert drive.open() == ()
    (done,) = drive.center.history(drive.account.id)
    assert done.choice is ConflictChoice.KEEP_LOCAL


def test_keep_the_online_version(qapp: QCoreApplication, tmp_path: Path) -> None:
    drive = Drive(tmp_path)
    change_both(drive)
    drive.run()
    (found,) = drive.open()
    drive.center.resolve(drive.account, found, ConflictChoice.KEEP_ONLINE)
    drive.run()
    assert drive.both_sides() == [{"plan.txt": "edited online"}] * 2
    assert drive.setup.backed_up() == {"plan.txt.conflict1": "edited here"}


def test_keep_both(qapp: QCoreApplication, tmp_path: Path) -> None:
    drive = Drive(tmp_path)
    change_both(drive)
    drive.run()
    (found,) = drive.open()
    drive.center.resolve(drive.account, found, ConflictChoice.KEEP_BOTH)
    drive.run()
    day = found.detected_at.astimezone().strftime("%Y-%m-%d")
    expected = {f"plan (local {day}).txt": "edited here", "plan.txt": "edited online"}
    assert drive.both_sides() == [expected] * 2
    assert drive.open() == ()  # the renames made no new conflict


def test_a_policy_picks_the_winner_and_keeps_the_loser(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    drive = Drive(tmp_path, ConflictPolicy.NEWER)
    change_both(drive)  # the online edit is five minutes newer
    drive.run()

    expected = {"plan.txt": "edited online", "plan.txt.conflict1": "edited here"}
    assert drive.both_sides() == [expected] * 2
    (found,) = drive.open()
    assert found.online_copy == PurePosixPath("plan.txt")
    # The policy's decision can still be reversed.
    drive.center.resolve(drive.account, found, ConflictChoice.KEEP_LOCAL)
    drive.run()
    assert drive.both_sides() == [{"plan.txt": "edited here"}] * 2


def test_several_files_and_awkward_names(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    drive = Drive(tmp_path)
    names = ["file1.txt", "file2.txt"]
    (drive.setup.local / "a - b.txt").write_text("x")
    drive.run()  # the new file is on both sides now
    names.append("a - b.txt")
    for name in names:
        change_both(drive, name)
    drive.run()

    assert sorted(str(c.path) for c in drive.open()) == sorted(names)
    for found in drive.open():
        drive.center.resolve(drive.account, found, ConflictChoice.KEEP_LOCAL)
    drive.run()
    for name in names:
        for side in (drive.setup.local, drive.setup.remote):
            assert (side / name).read_text() == "edited here"
            assert not list(side.glob(f"{name}.conflict*"))


def test_nothing_moves_while_a_run_is_going(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    drive = Drive(tmp_path)
    change_both(drive)
    drive.run()
    (found,) = drive.open()

    drive.setup.provider.sync_now(drive.account)
    assert drive.setup.status().is_active
    with pytest.raises(ConflictResolutionError, match="is synchronizing"):
        drive.center.resolve(drive.account, found, ConflictChoice.KEEP_LOCAL)
    wait_until(lambda: not drive.setup.status().is_active, timeout_ms=20_000)
    drive.center.resolve(drive.account, found, ConflictChoice.KEEP_LOCAL)


def test_conflicts_outlive_a_restart(qapp: QCoreApplication, tmp_path: Path) -> None:
    drive = Drive(tmp_path)
    change_both(drive)
    drive.run()
    later = center_for(tmp_path, drive.setup.backups, lambda _: SyncState.STOPPED)
    (found,) = later.open_conflicts(drive.account.id)
    later.resolve(drive.account, found, ConflictChoice.KEEP_BOTH)
    again = center_for(tmp_path, drive.setup.backups, lambda _: SyncState.STOPPED)
    assert again.open_conflicts(drive.account.id) == ()
    assert len(again.history(drive.account.id)) == 1


SAFE_BACKUP = (
    "The local item is out-of-sync with OneDrive, preserving to preserve existing "
    "file and prevent local data loss: ./Docs/budget.xlsx -> "
    "./Docs/budget-laptop-safeBackup-0001.xlsx"
)


def test_onedrive_keeps_this_computers_version(tmp_path: Path) -> None:
    onedrive = OneDrive(tmp_path)
    folder = onedrive.account.sync_target.local_path
    (folder / "Docs").mkdir(parents=True)
    # What the client leaves: the online version under the name, this
    # computer's beside it.
    (folder / "Docs" / "budget.xlsx").write_text("edited online")
    (folder / "Docs" / "budget-laptop-safeBackup-0001.xlsx").write_text("edited here")
    backups = tmp_path / "backups"
    center = center_for(
        tmp_path, backups, lambda a: onedrive.provider.get_status(a).state
    )
    onedrive.provider._on_conflicts = center.record
    onedrive.sign_in()
    onedrive.provider.start_sync(onedrive.account)
    onedrive.runner.last.emit(SAFE_BACKUP)
    (found,) = center.open_conflicts(onedrive.account.id)
    with pytest.raises(ConflictResolutionError, match="is synchronizing"):
        center.resolve(onedrive.account, found, ConflictChoice.KEEP_LOCAL)
    onedrive.runner.last.finish(
        ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
    )

    assert found.online_copy == PurePosixPath("Docs/budget.xlsx")
    center.resolve(onedrive.account, found, ConflictChoice.KEEP_LOCAL)

    assert {p.name: p.read_text() for p in (folder / "Docs").iterdir()} == {
        "budget.xlsx": "edited here"
    }
    (aside,) = [p for p in backups.rglob("*") if p.is_file()]
    assert aside.read_text() == "edited online"
    assert aside.relative_to(backups).parts[-2:] == ("Docs", "budget.xlsx")
