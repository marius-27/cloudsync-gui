"""The two-way check file, with the real rclone bisync (--check-access)."""

import json
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import AccountProfile, SyncDirection, SyncState
from cloudsync_gui.infrastructure.providers.google_drive import (
    ACCESS_CHECK_FILE,
    RECONCILED_MARKER,
)
from tests.integration.test_google_drive_preview import account, make_app
from tests.integration.test_google_drive_sync_lifecycle import (
    REAL_RCLONE,
    Application,
    files,
)
from tests.integration.test_qt_process_runner import wait_until

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")


@pytest.fixture
def app(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Application]:
    application = make_app(tmp_path)
    yield application
    application.runner.shutdown(grace_period=1)


def run(app: Application, profile: AccountProfile, *, first: bool = False) -> None:
    if first:
        app.sync.reconcile(profile.account, confirmed=True)
    else:
        app.sync.sync_now(profile.account)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)


def last_bisync(app: Application) -> list[str]:
    return next(c for c in reversed(app.commands()) if "bisync" in c)


@pytest.fixture
def merged(app: Application) -> AccountProfile:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    local = profile.account.sync_target.local_path
    (local / "notes.txt").write_text("notes")
    run(app, profile, first=True)
    assert app.sync.status(profile.account).state is SyncState.STOPPED
    return profile


def test_the_first_run_puts_the_check_file_on_both_sides(
    app: Application, merged: AccountProfile
) -> None:
    local = merged.account.sync_target.local_path
    for side in (local, app.online):
        assert "do not delete" in (side / ACCESS_CHECK_FILE).read_text()
    assert "--check-access" not in last_bisync(app)  # it was copied by that run
    run(app, merged)
    assert app.sync.status(merged.account).state is SyncState.STOPPED
    command = last_bisync(app)
    assert command[command.index("--check-filename") + 1] == ACCESS_CHECK_FILE


def test_a_drive_folder_moved_away_online_stops_everything(
    app: Application, merged: AccountProfile
) -> None:
    local = merged.account.sync_target.local_path
    shutil.move(app.online, app.root / "moved-online")  # renamed in Drive
    app.online.mkdir()
    (local / "new.txt").write_text("new here")
    run(app, merged)

    status = app.sync.status(merged.account)
    assert status.state is SyncState.ERROR
    assert "Google Drive folder" in (status.error_message or "")
    assert "is empty" in (status.error_message or "")  # bisync's own check
    assert not status.reconciliation_required
    assert files(local) == {"notes.txt": "notes", "new.txt": "new here"}
    assert files(app.online) == {}  # nothing uploaded into the wrong place

    # Moved back: the next run simply goes on (no new full comparison).
    shutil.rmtree(app.online)
    shutil.move(app.root / "moved-online", app.online)
    run(app, merged)
    assert app.sync.status(merged.account).state is SyncState.STOPPED
    assert files(app.online) == files(local)


def test_the_wrong_drive_folder_is_caught_by_the_check_file(
    app: Application, merged: AccountProfile
) -> None:
    """Not empty, but without the check file: e.g. another folder put there."""
    local = merged.account.sync_target.local_path
    (app.online / ACCESS_CHECK_FILE).unlink()
    (local / "notes.txt").unlink()
    run(app, merged)
    status = app.sync.status(merged.account)
    assert status.state is SyncState.ERROR
    assert "check file" in (status.error_message or "")
    assert "missing from the Google Drive folder" in (status.error_message or "")
    assert files(app.online) == {"notes.txt": "notes"}  # not deleted online


def test_a_check_file_deleted_here_is_explained(
    app: Application, merged: AccountProfile
) -> None:
    local = merged.account.sync_target.local_path
    (local / ACCESS_CHECK_FILE).unlink()
    run(app, merged)
    status = app.sync.status(merged.account)
    assert status.state is SyncState.ERROR
    message = status.error_message or ""
    assert "missing from the folder" in message and "copy it back" in message
    assert (app.online / ACCESS_CHECK_FILE).exists()  # not deleted online
    assert not (local / ACCESS_CHECK_FILE).exists()  # never recreated silently


def test_accounts_merged_before_the_check_get_it_on_their_next_run(
    app: Application, merged: AccountProfile
) -> None:
    local = merged.account.sync_target.local_path
    # As left by an earlier version: no check file, no record of it.
    for side in (local, app.online):
        (side / ACCESS_CHECK_FILE).unlink()
    marker = app.configs.workdir(merged.id) / RECONCILED_MARKER
    data = json.loads(marker.read_text())
    del data["access_check"]
    marker.write_text(json.dumps(data))
    run(app, merged)  # the regular run after the bisync state of the merge
    assert app.sync.status(merged.account).state is SyncState.STOPPED
    assert "--check-access" not in last_bisync(app)
    assert (app.online / ACCESS_CHECK_FILE).exists()

    run(app, merged)
    assert app.sync.status(merged.account).state is SyncState.STOPPED
    assert "--check-access" in last_bisync(app)
