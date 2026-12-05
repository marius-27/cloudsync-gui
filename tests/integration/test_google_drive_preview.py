"""Dry runs of Google Drive accounts with the real rclone: nothing changes."""

import sys
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.errors import SyncAlreadyRunningError
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    PreviewAction,
    PreviewFailure,
    ProviderType,
    SyncDirection,
    SyncPreview,
    SyncState,
    SyncTarget,
    new_account_id,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from tests.fakes import InMemoryCredentialStore
from tests.integration.test_google_drive_sync_lifecycle import (
    REAL_RCLONE,
    WRAPPER,
    Application,
    files,
    sign_in,
    wire,
)
from tests.integration.test_qt_process_runner import wait_until

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")


def make_app(tmp_path: Path) -> Application:
    """The application's Google Drive objects over the real rclone (stage 10's
    wrapper: a local folder plays the part of Google Drive)."""
    assert REAL_RCLONE is not None
    local_remote = tmp_path / "local-remote.conf"
    local_remote.write_text("[gdrive]\ntype = local\n")
    rclone = tmp_path / "rclone"
    rclone.write_text(
        WRAPPER.format(
            python=sys.executable,
            log=str(tmp_path / "commands.jsonl"),
            counter=str(tmp_path / "sign-ins"),
            local_config=str(local_remote),
            extra=str(tmp_path / "extra-arguments"),
            rclone=REAL_RCLONE,
        )
    )
    rclone.chmod(0o755)
    return wire(tmp_path, QtProcessRunner(), rclone, InMemoryCredentialStore())


@pytest.fixture
def app(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Application]:
    application = make_app(tmp_path)
    yield application
    application.runner.shutdown(grace_period=1)


def account(app: Application, direction: SyncDirection) -> AccountProfile:
    local = app.root / "home" / "Drive"
    local.mkdir(parents=True)
    app.online.mkdir()
    profile = AccountProfile(
        account=CloudAccount(
            id=new_account_id(ProviderType.GOOGLE_DRIVE),
            display_name="Work",
            provider=ProviderType.GOOGLE_DRIVE,
            sync_target=SyncTarget(
                local_path=local,
                remote_path=PurePosixPath(app.online.as_posix()),
                direction=direction,
            ),
        ),
        created_at=datetime.now(UTC),
    )
    app.accounts.save(profile)
    sign_in(app, profile)
    return profile


def preview(app: Application, profile: AccountProfile) -> SyncPreview:
    results: list[SyncPreview | PreviewFailure] = []
    app.sync.preview(profile.account, results.append)
    wait_until(lambda: bool(results), 30_000)
    (result,) = results
    assert isinstance(result, SyncPreview), result
    return result


def both_sides(app: Application, profile: AccountProfile) -> tuple[object, ...]:
    local = profile.account.sync_target.local_path
    return (
        files(local),
        files(app.online),
        files(app.backups) if app.backups.exists() else {},
    )


def test_the_first_two_way_run_is_previewed_and_nothing_changes(
    app: Application,
) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    local = profile.account.sync_target.local_path
    (local / "mine.txt").write_text("only here")
    (local / "Thesis").mkdir()
    (local / "Thesis" / "chapter.txt").write_text("my chapter")
    (app.online / "shared.txt").write_text("only online")
    before = both_sides(app, profile)

    result = preview(app, profile)
    assert result.count(PreviewAction.UPLOAD) == 2
    assert result.count(PreviewAction.DOWNLOAD) == 1
    assert result.deletions == 0
    assert set(result.examples[PreviewAction.UPLOAD]) == {
        "mine.txt",
        "Thesis/chapter.txt",
    }
    assert result.examples[PreviewAction.DOWNLOAD] == ("shared.txt",)

    assert both_sides(app, profile) == before
    assert app.sync.status(profile.account).state is SyncState.STOPPED
    # Still not merged: the real first run must still be confirmed.
    app.sync.sync_now(profile.account)
    assert app.sync.status(profile.account).reconciliation_required


def test_a_download_previews_what_it_would_replace(app: Application) -> None:
    profile = account(app, SyncDirection.DOWNLOAD_ONLY)
    local = profile.account.sync_target.local_path
    (local / "notes.txt").write_text("local version")
    (app.online / "notes.txt").write_text("the online version")
    (app.online / "new.txt").write_text("new")
    before = both_sides(app, profile)

    result = preview(app, profile)
    assert result.count(PreviewAction.DOWNLOAD) == 2
    assert result.examples[PreviewAction.REPLACE_LOCAL] == ("notes.txt",)
    assert result.count(PreviewAction.UPLOAD) == 0
    assert both_sides(app, profile) == before


def test_an_upload_previews_what_it_would_send(app: Application) -> None:
    profile = account(app, SyncDirection.UPLOAD_ONLY)
    (profile.account.sync_target.local_path / "draft.txt").write_text("draft")
    result = preview(app, profile)
    assert result.examples == {PreviewAction.UPLOAD: ("draft.txt",)}
    assert files(app.online) == {}


def test_deletions_of_a_regular_two_way_run_are_previewed(app: Application) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    local = profile.account.sync_target.local_path
    for name in ("a.txt", "b.txt", "c.txt"):
        (local / name).write_text(name)
    app.sync.reconcile(profile.account, confirmed=True)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    assert files(app.online) == files(local)

    (local / "a.txt").unlink()  # to be deleted online
    (app.online / "b.txt").unlink()  # to be deleted here (into the backup)
    before = both_sides(app, profile)
    result = preview(app, profile)
    assert result.examples.get(PreviewAction.DELETE_ONLINE) == ("a.txt",)
    assert result.examples.get(PreviewAction.DELETE_LOCAL) == ("b.txt",)
    assert both_sides(app, profile) == before

    # The real run does what was previewed.
    app.sync.sync_now(profile.account)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    assert files(local) == files(app.online) == {"c.txt": "c.txt"}


def test_no_preview_while_the_account_runs(app: Application) -> None:
    profile = account(app, SyncDirection.UPLOAD_ONLY)
    (profile.account.sync_target.local_path / "big.bin").write_bytes(b"x" * 3_000_000)
    app.extra.write_text("--bwlimit 1M")
    app.sync.sync_now(profile.account)
    try:
        with pytest.raises(SyncAlreadyRunningError):
            app.sync.preview(profile.account, lambda _: None)
    finally:
        app.extra.unlink()
        app.sync.stop(profile.account)
        wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)


def test_a_cancelled_preview_reports_nothing_and_frees_the_account(
    app: Application,
) -> None:
    profile = account(app, SyncDirection.UPLOAD_ONLY)
    (profile.account.sync_target.local_path / "big.bin").write_bytes(b"x" * 3_000_000)
    app.extra.write_text("--bwlimit 1M")
    results: list[object] = []
    cancel = app.sync.preview(profile.account, results.append)
    app.extra.unlink()
    cancel()
    wait_until(lambda: app.runner.running_count == 0, 30_000)
    assert results == []
    app.sync.sync_now(profile.account)  # the lock was released
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    assert app.sync.status(profile.account).state is SyncState.STOPPED
