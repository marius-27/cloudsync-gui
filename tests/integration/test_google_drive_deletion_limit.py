"""The account's deletion limit reaches the real rclone bisync."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import SyncDirection, SyncState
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


@pytest.mark.parametrize(("limit", "stops"), [(20, True), (50, False)])
def test_deleting_a_third_of_the_files(
    app: Application, limit: int, stops: bool
) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    local = profile.account.sync_target.local_path
    for name in ("a.txt", "b.txt", "c.txt"):
        (local / name).write_text(name)
    app.sync.reconcile(profile.account, confirmed=True)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    profile = profile.with_deletion_limit(limit)
    app.accounts.save(profile)

    (local / "a.txt").unlink()  # one of three: 33 %
    app.sync.sync_now(profile.account)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    status = app.sync.status(profile.account)
    if stops:
        assert status.state is SyncState.ERROR
        assert "a.txt" in files(app.online)  # nothing was deleted online
    else:
        assert status.state is SyncState.STOPPED, status.error_message
        assert "a.txt" not in files(app.online)
    command = next(
        c for c in reversed(app.commands()) if "bisync" in c and "--resync" not in c
    )
    assert command[command.index("--max-delete") + 1] == str(limit)


def test_a_confirmed_run_deletes_past_the_limit_once(app: Application) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    local = profile.account.sync_target.local_path
    for name in ("a.txt", "b.txt", "c.txt"):
        (local / name).write_text(name)
    app.sync.reconcile(profile.account, confirmed=True)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    profile = profile.with_deletion_limit(20)
    app.accounts.save(profile)

    (local / "a.txt").unlink()
    app.sync.sync_now(profile.account)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    status = app.sync.status(profile.account)
    assert status.state is SyncState.ERROR
    assert status.deletion_limit_exceeded

    app.sync.sync_past_deletion_limit(profile.account, confirmed=True)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    status = app.sync.status(profile.account)
    assert status.state is SyncState.STOPPED, status.error_message
    assert "a.txt" not in files(app.online)
    assert "--force" in app.commands()[-1]

    # Only that run: the next one stops at the limit again.
    (local / "b.txt").unlink()  # one of two: 50 %
    app.sync.sync_now(profile.account)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    assert "--force" not in app.commands()[-1]
    assert app.sync.status(profile.account).deletion_limit_exceeded
    assert "b.txt" in files(app.online)
