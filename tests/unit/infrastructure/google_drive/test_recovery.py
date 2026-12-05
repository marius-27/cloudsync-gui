"""Recovering two-way runs: lost state, stale locks, leftover processes."""

import json
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import CloudAccount, SyncState
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.processes.inspection import RunningProcess
from cloudsync_gui.infrastructure.providers.google_drive import RECONCILED_MARKER
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    forget_reconciliation,
    remove_stale_locks,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    lock_found,
    needs_resync,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    LOCKED_BY_EARLIER_RUN,
    STATE_LOST,
)
from tests.unit.infrastructure.google_drive.test_download import OK
from tests.unit.infrastructure.google_drive.test_provider import Harness
from tests.unit.infrastructure.google_drive.test_two_way import reconciled

LISTINGS_LOST = (
    "ERROR : Bisync critical error: cannot find prior Path1 or Path2 listings, "
    "likely due to critical error on prior run"
)
LOCK_LINE = "NOTICE: Failed to bisync: prior lock file found: /w/l..r.lck"
FAILED = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=7)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def stale_lock(harness: Harness, account: CloudAccount) -> Path:
    lock = harness.store.workdir(account.id) / "home_u_Drive..gdrive_.lck"
    lock.write_text(json.dumps({"Session": "x", "PID": "999999"}))
    return lock


class TestOutput:
    @pytest.mark.parametrize(
        "line",
        [
            LISTINGS_LOST,
            "NOTICE: Bisync aborted. Must run --resync to recover.",
            "ERROR : must run --resync to recover",
        ],
    )
    def test_state_lost(self, line: str) -> None:
        assert needs_resync(line)

    @pytest.mark.parametrize(
        "line",
        [
            "ERROR : Bisync aborted. Error is retryable without --resync due to "
            "--resilient mode.",
            "NOTICE: Failed to bisync: too many deletes",
        ],
    )
    def test_other_lines(self, line: str) -> None:
        assert not needs_resync(line)

    def test_lock_found(self) -> None:
        assert lock_found(LOCK_LINE)
        assert not lock_found("NOTICE: Failed to bisync: bisync aborted")


class TestHelpers:
    def test_forget_is_idempotent(self, tmp_path: Path) -> None:
        (tmp_path / RECONCILED_MARKER).write_text("{}")
        forget_reconciliation(tmp_path)
        forget_reconciliation(tmp_path)
        assert not (tmp_path / RECONCILED_MARKER).exists()

    def test_removes_only_lock_files(self, tmp_path: Path) -> None:
        (tmp_path / "a..b.lck").write_text('{"PID": "12"}')
        (tmp_path / "c..d.lck").write_text("not json")
        (tmp_path / "a..b.path1.lst").write_text("listing")
        (tmp_path / RECONCILED_MARKER).write_text("{}")
        target = tmp_path / "elsewhere.txt"
        target.write_text("keep")
        (tmp_path / "link.lck").symlink_to(target)

        removed = remove_stale_locks(tmp_path)

        assert sorted(p.name for p in removed) == ["a..b.lck", "c..d.lck"]
        assert (tmp_path / "a..b.path1.lst").exists()
        assert (tmp_path / RECONCILED_MARKER).exists()
        assert target.read_text() == "keep"


def test_two_way_runs_get_time_for_a_graceful_shutdown(harness: Harness) -> None:
    from cloudsync_gui.domain.models import SyncDirection
    from cloudsync_gui.infrastructure.providers.google_drive import (
        STOP_GRACE_PERIOD,
        TWO_WAY_STOP_GRACE_PERIOD,
    )

    two_way = reconciled(harness)
    harness.provider.sync_now(two_way)
    harness.provider.stop_sync(two_way)
    assert harness.runner.last.handle.stop_requests == [TWO_WAY_STOP_GRACE_PERIOD]
    assert TWO_WAY_STOP_GRACE_PERIOD >= 45  # bisync needed ~30 s in v1.76.0

    upload = CloudAccount(
        id=two_way.id.__class__("upload"),
        display_name="Upload",
        provider=two_way.provider,
        sync_target=type(two_way.sync_target)(
            local_path=two_way.sync_target.local_path,
            remote_path=two_way.sync_target.remote_path,
            direction=SyncDirection.UPLOAD_ONLY,
        ),
    )
    harness.sign_in(upload)
    harness.provider.sync_now(upload)
    harness.provider.stop_sync(upload)
    assert harness.runner.last.handle.stop_requests == [STOP_GRACE_PERIOD]


class TestProvider:
    def test_stale_lock_is_removed_before_running(self, harness: Harness) -> None:
        account = reconciled(harness)
        lock = stale_lock(harness, account)

        harness.provider.sync_now(account)

        assert not lock.exists()
        assert harness.provider.get_status(account).state is SyncState.SYNCING

    def test_lock_is_kept_when_processes_cannot_be_checked(
        self, harness: Harness
    ) -> None:
        def unreadable() -> list[RunningProcess]:
            raise OSError("no /proc")

        harness.provider._find_processes = unreadable
        account = reconciled(harness)
        lock = stale_lock(harness, account)

        harness.provider.sync_now(account)

        assert lock.exists()  # rclone itself decides; it expires on its own
        run = harness.runner.last
        run.emit(LOCK_LINE, OutputStream.STDERR)
        run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
        assert harness.provider.get_status(account).error_message == (
            LOCKED_BY_EARLIER_RUN
        )

    def test_leftover_rclone_keeps_lock_and_releases_ours(
        self, harness: Harness
    ) -> None:
        account = reconciled(harness)
        lock = stale_lock(harness, account)
        config = harness.store.config_file(account.id)
        harness.processes.append(
            RunningProcess(
                31337,
                Path("/usr/bin/rclone"),
                ("rclone", "--config", str(config), "bisync", "a", "b"),
            )
        )

        harness.provider.sync_now(account)

        assert "31337" in (harness.provider.get_status(account).error_message or "")
        assert harness.stopped == [31337]  # asked to stop, as Stop would
        assert lock.exists()  # it belongs to a process that is still there
        assert harness.runner.runs == []
        harness.processes.clear()
        harness.provider.sync_now(account)  # our own lock was released
        assert len(harness.runner.runs) == 1

    def test_lost_state_asks_for_a_new_reconciliation(self, harness: Harness) -> None:
        account = reconciled(harness)
        marker = harness.store.workdir(account.id) / RECONCILED_MARKER
        harness.provider.sync_now(account)
        run = harness.runner.last
        run.emit(LISTINGS_LOST, OutputStream.STDERR)
        run.emit(
            "ERROR : Bisync aborted. Error is retryable without --resync due to "
            "--resilient mode.",
            OutputStream.STDERR,
        )
        run.finish(FAILED)

        status = harness.provider.get_status(account)
        assert status.error_message == STATE_LOST
        assert status.reconciliation_required
        assert not marker.exists()

        harness.provider.sync_now(account)  # never retried blindly
        assert harness.provider.get_status(account).reconciliation_required
        assert len(harness.runner.runs) == 1
        harness.provider.reconcile(account)
        assert "--resync" in harness.runner.last.spec.arguments
        harness.runner.last.finish(OK)
        assert marker.exists()

    def test_one_way_runs_never_touch_bisync_state(self, harness: Harness) -> None:
        from cloudsync_gui.domain.models import SyncDirection

        account = harness.account(SyncDirection.UPLOAD_ONLY)
        harness.sign_in(account)
        (harness.root / "GoogleDrive").mkdir()
        harness.provider.sync_now(account)
        assert not harness.store.workdir(account.id).exists()
