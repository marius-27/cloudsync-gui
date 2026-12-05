"""Regular two-way runs with the real rclone bisync engine.

Uses the download tests' stand-in for rclone: the account's ``gdrive``
remote is a local folder playing the part of Google Drive.
"""

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import SyncDirection, SyncState
from tests.integration.test_google_drive_download import Setup, pytestmark
from tests.integration.test_qt_process_runner import wait_until

__all__ = ["pytestmark"]


def reconciled(tmp_path: Path) -> Setup:
    setup = Setup(tmp_path, SyncDirection.BIDIRECTIONAL)
    setup.local.mkdir()
    setup.remote.mkdir()
    for number in range(1, 7):
        (setup.local / f"file{number}.txt").write_text(str(number))
    (setup.local / "plan.txt").write_text("first plan")
    setup.provider.reconcile(setup.account)
    wait_until(lambda: not setup.status().is_active, timeout_ms=20_000)
    assert setup.status().state is SyncState.STOPPED, setup.status().error_message
    return setup


def edit(path: Path, text: str, timestamp: str) -> None:
    path.write_text(text)
    mtime = datetime.fromisoformat(timestamp).timestamp()
    os.utime(path, (mtime, mtime))


def test_changes_and_deletions_travel_both_ways(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = reconciled(tmp_path)
    (setup.local / "file1.txt").unlink()
    (setup.remote / "file2.txt").unlink()
    (setup.local / "new-here.txt").write_text("from this computer")
    (setup.remote / "new-online.txt").write_text("from Drive")

    setup.run()

    assert setup.status().state is SyncState.STOPPED, setup.status().error_message
    assert setup.status().last_sync_at is not None
    for side in (setup.local, setup.remote):
        assert not (side / "file1.txt").exists()
        assert not (side / "file2.txt").exists()
        assert (side / "new-here.txt").read_text() == "from this computer"
        assert (side / "new-online.txt").read_text() == "from Drive"
    # The local file removed because it was deleted online is kept aside.
    assert setup.backed_up() == {"file2.txt": "2"}


def test_a_file_changed_on_both_sides_is_kept_twice(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = reconciled(tmp_path)
    edit(setup.local / "plan.txt", "plan edited here", "2026-11-27T10:00:00")
    edit(setup.remote / "plan.txt", "plan edited online", "2026-11-27T10:05:00")

    setup.run()

    assert setup.status().state is SyncState.STOPPED, setup.status().error_message
    for side in (setup.local, setup.remote):
        assert not (side / "plan.txt").exists()
        assert (side / "plan.txt.conflict1").read_text() == "plan edited here"
        assert (side / "plan.txt.conflict2").read_text() == "plan edited online"


def test_mass_deletion_stops_without_changing_anything(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = reconciled(tmp_path)
    for number in range(1, 6):  # 5 of the 7 files vanish online
        (setup.remote / f"file{number}.txt").unlink()

    setup.run()

    status = setup.status()
    assert status.state is SyncState.ERROR
    assert (status.error_message or "").startswith(
        # 7 files and the check file, which bisync counts too.
        "The two-way synchronization stopped without changing anything: 5 of "
        "8 files disappeared in Google Drive, more than 50%, and would have "
        "been deleted on this computer as well."
    )
    assert sorted(p.name for p in setup.local.iterdir()) == [
        ".cloudsync-check",
        "file1.txt",
        "file2.txt",
        "file3.txt",
        "file4.txt",
        "file5.txt",
        "file6.txt",
        "plan.txt",
    ]
