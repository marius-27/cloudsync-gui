"""The first two-way synchronization with the real rclone bisync engine.

Uses the download tests' stand-in for rclone: the account's ``gdrive``
remote is a local folder playing the part of Google Drive.
"""

import os
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import SyncDirection, SyncState
from cloudsync_gui.infrastructure.providers.google_drive import (
    SYNC_NOT_AVAILABLE,
    is_reconciled,
)
from tests.integration.test_google_drive_download import Setup, pytestmark
from tests.integration.test_qt_process_runner import wait_until

__all__ = ["pytestmark"]

OLDER = datetime(2026, 1, 1).timestamp()
NEWER = datetime(2026, 1, 2).timestamp()


def write(path: Path, text: str, mtime: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    os.utime(path, (mtime, mtime))


def test_first_two_way_run_merges_without_deleting(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = Setup(tmp_path, SyncDirection.BIDIRECTIONAL)
    write(setup.local / "plan.txt", "edited here", NEWER)
    write(setup.remote / "plan.txt", "old online", OLDER)
    write(setup.local / "notes.txt", "old here", OLDER)
    write(setup.remote / "notes.txt", "edited online", NEWER)
    write(setup.local / "only-here.txt", "L", OLDER)
    write(setup.remote / "sub" / "only-online.txt", "R", OLDER)

    # Without consent nothing runs and nothing changes.
    setup.run()
    assert setup.status().reconciliation_required
    assert (setup.local / "notes.txt").read_text() == "old here"
    assert not (setup.remote / "only-here.txt").exists()

    setup.provider.reconcile(setup.account)
    wait_until(lambda: not setup.status().is_active, timeout_ms=20_000)

    status = setup.status()
    assert status.state is SyncState.STOPPED, status.error_message
    assert status.last_sync_at is not None
    for side in (setup.local, setup.remote):
        assert (side / "plan.txt").read_text() == "edited here"
        assert (side / "notes.txt").read_text() == "edited online"
        assert (side / "only-here.txt").read_text() == "L"
        assert (side / "sub" / "only-online.txt").read_text() == "R"
    # Only the losing local version is kept aside (D13, D15).
    assert setup.backed_up() == {"notes.txt": "old here"}
    workdir = setup.store.workdir(setup.account.id)
    assert is_reconciled(workdir, setup.local, f"gdrive:{setup.remote}")
    assert any(workdir.glob("*.path1.lst"))

    # Regular runs no longer ask for consent; they come with the next step.
    setup.run()
    assert setup.status().error_message == SYNC_NOT_AVAILABLE
    assert not setup.status().reconciliation_required
