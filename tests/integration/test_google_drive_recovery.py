"""Recovering two-way runs with the real rclone bisync engine.

Uses the download tests' stand-in for rclone: the account's ``gdrive``
remote is a local folder playing the part of Google Drive.
"""

import json
import os
import signal
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import SyncState
from cloudsync_gui.infrastructure.providers.google_drive.provider import STATE_LOST
from tests.integration.test_google_drive_download import pytestmark
from tests.integration.test_google_drive_two_way import reconciled
from tests.integration.test_qt_process_runner import wait_until

__all__ = ["pytestmark"]


def session_lock(workdir: Path) -> Path:
    listing = next(workdir.glob("*.path1.lst"))
    return listing.with_name(listing.name.removesuffix(".path1.lst") + ".lck")


def test_lost_listings_lead_to_a_confirmed_reconciliation(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = reconciled(tmp_path)
    workdir = setup.store.workdir(setup.account.id)
    for listing in workdir.glob("*.lst*"):
        listing.unlink()
    (setup.local / "while-lost.txt").write_text("new")

    setup.run()

    status = setup.status()
    assert status.error_message == STATE_LOST
    assert status.reconciliation_required
    assert not (setup.remote / "while-lost.txt").exists()

    setup.provider.reconcile(setup.account)
    wait_until(lambda: not setup.status().is_active, timeout_ms=20_000)
    setup.run()
    assert setup.status().state is SyncState.STOPPED, setup.status().error_message
    assert (setup.remote / "while-lost.txt").read_text() == "new"


def test_lock_left_by_a_killed_run_is_cleared(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = reconciled(tmp_path)
    workdir = setup.store.workdir(setup.account.id)
    # What bisync leaves behind when it is killed (SIGKILL) mid-run.
    session_lock(workdir).write_text(
        json.dumps({"Session": "x", "PID": "999999", "TimeExpires": "2099-01-01"})
    )
    (setup.local / "after-crash.txt").write_text("new")

    setup.run()

    assert setup.status().state is SyncState.STOPPED, setup.status().error_message
    assert (setup.remote / "after-crash.txt").read_text() == "new"
    assert not any(workdir.glob("*.lck"))


def test_a_stopped_run_leaves_a_safe_state(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    """Stop in the middle of a transfer, then synchronize again.

    bisync's graceful shutdown (v1.76.0) usually saves usable listings, and
    the next run continues with --recover. Now and then, depending on the
    moment it is stopped, it ends with "bisync aborted" instead and keeps no
    listings (seen about once in ten full test runs). Either way nothing is
    left half-done, and without listings the next run never guesses: it asks
    for a confirmed reconciliation.
    """
    setup = reconciled(tmp_path)
    (setup.local / "big.bin").write_bytes(b"x" * (8 * 1024 * 1024))
    setup.extra.write_text("--bwlimit 512k")

    setup.provider.sync_now(setup.account)
    wait_until(
        lambda: any(setup.remote.glob("*.partial")) or not setup.status().is_active,
        timeout_ms=20_000,
    )
    setup.provider.stop_sync(setup.account)
    # bisync's graceful shutdown takes about 30 s (v1.76.0); it is given 60.
    wait_until(lambda: not setup.status().is_active, timeout_ms=70_000)
    assert setup.status().state is SyncState.STOPPED
    workdir = setup.store.workdir(setup.account.id)
    # It cleaned up by itself: no lock and no partial file.
    assert not any(workdir.glob("*.lck"))
    assert not any(setup.remote.glob("*.partial"))
    listings_kept = any(workdir.glob("*.path1.lst"))

    setup.extra.unlink()
    setup.run()

    status = setup.status()
    if listings_kept:
        # --recover: no --resync and no confirmation needed.
        assert status.state is SyncState.STOPPED, status.error_message
        assert not status.reconciliation_required
    else:
        assert status.error_message == STATE_LOST
        assert status.reconciliation_required
        setup.provider.reconcile(setup.account)
        wait_until(lambda: not setup.status().is_active, timeout_ms=20_000)
        assert setup.status().state is SyncState.STOPPED
    assert (setup.remote / "big.bin").stat().st_size == 8 * 1024 * 1024


def rclone_working_on(folder: Path) -> int:
    """The process id of the rclone transferring into ``folder``."""
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            arguments = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if b"bisync" in arguments and str(folder).encode() in arguments:
            return int(entry.name)
    raise AssertionError(f"No rclone works on {folder}")


def test_a_download_cut_short_by_a_kill_is_never_uploaded(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    """Checked with rclone v1.76.0, without the provider's cleanup: killed
    while downloading, bisync leaves ``big.bin.<8 hex>.partial`` locally; if
    the file is then deleted online, the next run uploads that half file to
    Drive under its odd name, and it stays on both sides (D36)."""
    setup = reconciled(tmp_path)
    (setup.remote / "big.bin").write_bytes(b"x" * (8 * 1024 * 1024))
    setup.extra.write_text("--bwlimit 512k")

    setup.provider.sync_now(setup.account)
    # rclone creates the partial file before it writes the first bytes. Wait
    # for actual content so the test exercises recovery of a partial download.
    wait_until(
        lambda: any(
            p.stat().st_size > 0 for p in setup.local.glob("big.bin.*.partial")
        ),
        timeout_ms=20_000,
    )
    os.kill(rclone_working_on(setup.local), signal.SIGKILL)  # as the system would
    wait_until(lambda: not setup.status().is_active, timeout_ms=20_000)
    (partial,) = setup.local.glob("big.bin.*.partial")  # rclone left it

    (setup.remote / "big.bin").unlink()  # meanwhile, deleted online
    setup.extra.unlink()
    setup.run()

    status = setup.status()
    assert status.state is SyncState.STOPPED, status.error_message
    assert not any(setup.remote.glob("*.partial")), "half a file uploaded"
    assert not any(setup.local.glob("*.partial"))
    (kept,) = setup.backups.rglob(partial.name)  # moved, never deleted
    assert 0 < kept.stat().st_size < 8 * 1024 * 1024
    assert "unfinished download" in (status.warning_message or "")
    # Nothing else changed: the next run has nothing to do.
    setup.run()
    assert setup.status().state is SyncState.STOPPED
    assert sorted(p.name for p in setup.remote.iterdir()) == sorted(
        p.name for p in setup.local.iterdir()
    )
