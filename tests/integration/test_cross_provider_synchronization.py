"""OneDrive and Google Drive synchronizing on one computer at the same time.

The application's SyncService drives both providers, as main.py wires them:
OneDrive with a script behaving like the client v2.5.12 (two-way, watching
continuously), Google Drive with the real rclone and a local folder playing
the part of Drive (two-way, reconciled). Each service keeps working while
the other runs, fails or stops; folders that overlap across services are
refused before any engine starts; quitting stops both cleanly.
"""

import os
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.errors import OverlappingSyncError
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncState,
)
from tests.integration.test_google_drive_download import Setup, pytestmark
from tests.integration.test_google_drive_recovery import rclone_working_on
from tests.integration.test_google_drive_two_way import reconciled
from tests.integration.test_interrupted_synchronization import OneDrive
from tests.integration.test_qt_process_runner import wait_until

__all__ = ["pytestmark"]  # skipped without rclone, like the Google tests


@dataclass
class Both:
    onedrive: OneDrive
    google: Setup
    sync: SyncService

    @property
    def accounts(self) -> list[CloudAccount]:
        return [self.onedrive.account, self.google.account]

    def profiles(self) -> list[AccountProfile]:
        created = datetime(2026, 12, 4, tzinfo=UTC)
        return [AccountProfile(account=a, created_at=created) for a in self.accounts]

    def wait_until_ended(self, account: CloudAccount) -> None:
        wait_until(lambda: not self.sync.status(account).is_active, timeout_ms=30_000)


def both_services(root: Path, onedrive_folder: Path | None = None) -> Both:
    (root / "google").mkdir()
    google = reconciled(root / "google")
    (root / "onedrive").mkdir()
    onedrive = OneDrive(root / "onedrive")
    if onedrive_folder is not None:
        target = replace(onedrive.account.sync_target, local_path=onedrive_folder)
        onedrive.account = replace(onedrive.account, sync_target=target)
        onedrive.store.mark_two_way_ready(onedrive.account.id, onedrive_folder)
    providers: dict[ProviderType, CloudProvider] = {
        ProviderType.ONEDRIVE: onedrive.provider,
        ProviderType.GOOGLE_DRIVE: google.provider,
    }
    accounts: list[CloudAccount] = []
    both = Both(
        onedrive,
        google,
        SyncService(providers.__getitem__, accounts=lambda: list(accounts)),
    )
    accounts.extend(both.accounts)
    return both


@pytest.fixture
def both(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Both]:
    made = both_services(tmp_path)
    yield made
    stop_everything(made)


def stop_everything(both: Both) -> None:
    both.sync.stop_all(both.profiles())
    for account in both.accounts:
        both.wait_until_ended(account)
    both.onedrive.runner.shutdown(grace_period=2)


def test_both_services_synchronize_side_by_side(both: Both) -> None:
    both.sync.start(both.onedrive.account)
    wait_until(lambda: both.onedrive.status().state is SyncState.IDLE, 10_000)

    (both.google.local / "from-this-computer.txt").write_text("hello")
    both.sync.sync_now(both.google.account)
    both.wait_until_ended(both.google.account)

    google = both.sync.status(both.google.account)
    assert google.state is SyncState.STOPPED, google.error_message
    assert (both.google.remote / "from-this-computer.txt").read_text() == "hello"
    # OneDrive kept watching all along: never stopped, never started again.
    assert both.onedrive.status().state is SyncState.IDLE
    assert both.onedrive.client_events() == ["monitor normal"]


def test_a_failing_service_leaves_the_other_working(both: Both) -> None:
    both.onedrive.mode.write_text("corrupt")  # its database was damaged
    both.sync.start(both.onedrive.account)
    both.wait_until_ended(both.onedrive.account)
    assert both.onedrive.status().state is SyncState.ERROR

    (both.google.local / "still-works.txt").write_text("yes")
    both.sync.sync_now(both.google.account)
    both.wait_until_ended(both.google.account)

    google = both.sync.status(both.google.account)
    assert google.state is SyncState.STOPPED, google.error_message
    assert not google.reconciliation_required  # OneDrive's need is not Google's
    assert (both.google.remote / "still-works.txt").exists()
    assert both.onedrive.status().reconciliation_required


def test_folders_overlapping_across_services_are_refused_before_any_run(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    """Two engines on the same files would undo each other's changes."""
    google_parent = tmp_path / "google"  # holds the Google Drive folder
    both = both_services(tmp_path, onedrive_folder=google_parent)
    try:
        both.sync.start(both.onedrive.account)
        wait_until(lambda: both.onedrive.status().is_active, 10_000)
        (both.google.local / "not-yet.txt").write_text("wait")
        before = both.sync.status(both.google.account)

        with pytest.raises(OverlappingSyncError, match="is synchronizing"):
            both.sync.sync_now(both.google.account)

        assert both.sync.status(both.google.account) == before  # nothing ran
        assert not (both.google.remote / "not-yet.txt").exists()

        # Once OneDrive has stopped, Google Drive may run.
        both.sync.stop(both.onedrive.account)
        both.wait_until_ended(both.onedrive.account)
        both.sync.sync_now(both.google.account)
        both.wait_until_ended(both.google.account)
        assert (both.google.remote / "not-yet.txt").read_text() == "wait"
    finally:
        stop_everything(both)


def test_quitting_stops_both_engines_cleanly(both: Both) -> None:
    both.sync.start(both.onedrive.account)
    wait_until(lambda: both.onedrive.status().state is SyncState.IDLE, 10_000)
    # Still downloading when we quit; a two-way rclone asked to stop first
    # finishes the file it is on (about 4 s here), then ends.
    (both.google.remote / "big.bin").write_bytes(b"x" * (2 * 1024 * 1024))
    both.google.extra.write_text("--bwlimit 512k")
    both.sync.sync_now(both.google.account)
    wait_until(lambda: any(both.google.local.glob("big.bin.*.partial")), 20_000)
    rclone = rclone_working_on(both.google.local)

    asked = both.sync.stop_all(both.profiles())

    assert {p.account.id for p in asked} == {a.id for a in both.accounts}
    # Both were asked at once, each by its own service; the download would
    # also end by itself, so being asked is checked before it can.
    for account in both.accounts:
        assert both.sync.status(account).state is SyncState.STOPPING
    for account in both.accounts:
        both.wait_until_ended(account)
    for account in both.accounts:
        status = both.sync.status(account)
        assert status.state is SyncState.STOPPED, status.error_message
    assert both.onedrive.client_events()[-1] == "stopped"  # SIGTERM, not killed
    with pytest.raises(ProcessLookupError):
        os.kill(rclone, 0)  # rclone has ended too
