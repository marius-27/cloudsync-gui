"""Listing Drive folders with the real rclone (a local folder plays Drive)."""

from collections.abc import Iterator
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.selection import FolderBrowsing
from cloudsync_gui.domain.models import (
    FolderListing,
    FolderListingFailure,
    SyncDirection,
)
from cloudsync_gui.infrastructure.local_folders import list_local_folders
from tests.integration.test_google_drive_preview import account, make_app
from tests.integration.test_google_drive_sync_lifecycle import (
    REAL_RCLONE,
    Application,
)
from tests.integration.test_qt_process_runner import wait_until

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")


@pytest.fixture
def app(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Application]:
    application = make_app(tmp_path)
    yield application
    application.runner.shutdown(grace_period=1)


def browse(
    app: Application, folder: str | None
) -> FolderListing | FolderListingFailure:
    profile = app.accounts.list_all()[0]
    results: list[FolderListing | FolderListingFailure] = []
    browsing = FolderBrowsing(app.sync._resolve_provider)
    browsing.list_folders(
        profile.account,
        None if folder is None else PurePosixPath(folder),
        results.append,
    )
    wait_until(lambda: bool(results), 30_000)
    return results[0]


def test_folders_one_level_at_a_time(app: Application) -> None:
    account(app, SyncDirection.BIDIRECTIONAL)
    for folder in ("Work/2026", "Photos [2023]/Raw", "Café", "Work/Old"):
        (app.online / folder).mkdir(parents=True)
    (app.online / "notes.txt").write_text("a file, not listed")
    (app.online / "Work" / "plan.txt").write_text("x")

    assert browse(app, None) == FolderListing(None, ("Café", "Photos [2023]", "Work"))
    assert browse(app, "Work") == FolderListing(PurePosixPath("Work"), ("2026", "Old"))
    assert browse(app, "Photos [2023]") == FolderListing(
        PurePosixPath("Photos [2023]"), ("Raw",)
    )
    assert browse(app, "Work/2026") == FolderListing(PurePosixPath("Work/2026"), ())


def test_a_missing_folder_is_reported(app: Application) -> None:
    account(app, SyncDirection.BIDIRECTIONAL)
    result = browse(app, "Gone")
    assert isinstance(result, FolderListingFailure)
    assert not result.sign_in_required


def test_listing_changes_nothing(app: Application) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    (app.online / "Work").mkdir()
    before = sorted(p.as_posix() for p in app.root.rglob("*") if "cache" not in p.parts)
    browse(app, None)
    after = sorted(p.as_posix() for p in app.root.rglob("*") if "cache" not in p.parts)
    assert [p for p in after if p not in before and "commands" not in p] == []
    assert not app.sync.status(profile.account).is_active


def test_this_computer_and_drive_together(app: Application) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    local = profile.account.sync_target.local_path
    for folder in ("Work", "Drafts"):
        (local / folder).mkdir()
    for folder in ("Work", "Shared"):
        (app.online / folder).mkdir()
    results: list[FolderListing | FolderListingFailure] = []
    browsing = FolderBrowsing(app.sync._resolve_provider, list_local_folders)
    browsing.list_both(profile.account, None, results.append)
    wait_until(lambda: bool(results), 30_000)
    assert results == [
        FolderListing(
            None,
            ("Drafts", "Shared", "Work"),
            only_here=frozenset({"Drafts"}),
            only_online=frozenset({"Shared"}),
        )
    ]
