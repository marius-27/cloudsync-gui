"""Google Drive accounts synchronizing only some folders (D29), real rclone.

A local folder plays the part of Google Drive.
"""

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountProfile,
    SelectiveSync,
    SyncDirection,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    RECONCILED_MARKER,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    SELECTION_CHANGED,
)
from tests.integration.test_google_drive_preview import account, make_app
from tests.integration.test_google_drive_sync_lifecycle import (
    REAL_RCLONE,
    Application,
    files,
)
from tests.integration.test_qt_process_runner import wait_until

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")

FOLDERS = {
    "Work/report.txt": "report",
    "Work/Old/draft.txt": "draft",
    "Music/song.txt": "song",
    "Photos [2023]/a.txt": "photo",
    "a*b/odd.txt": "odd",
    "notes.txt": "notes",
}


@pytest.fixture
def app(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Application]:
    application = make_app(tmp_path)
    yield application
    application.runner.shutdown(grace_period=1)


def fill(folder: Path) -> None:
    for name, text in FOLDERS.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text)


def finish(app: Application, profile: AccountProfile) -> SyncStatus:
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    return app.sync.status(profile.account)


def run(app: Application, profile: AccountProfile) -> SyncStatus:
    app.sync.sync_now(profile.account)
    return finish(app, profile)


def choose(
    app: Application, profile: AccountProfile, selection: SelectiveSync
) -> AccountProfile:
    chosen = profile.with_selection(selection)
    app.accounts.save(chosen)
    return chosen


def test_a_changed_selection_waits_for_a_confirmed_comparison_and_leaves_the_rest(
    app: Application,
) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    local, online = profile.account.sync_target.local_path, app.online
    fill(local)
    app.sync.reconcile(profile.account, confirmed=True)
    assert finish(app, profile).state is SyncState.STOPPED
    assert files(online) == FOLDERS

    profile = choose(app, profile, SelectiveSync.only(["Work"], ["Work/Old"]))
    status = run(app, profile)
    assert status.reconciliation_required
    assert status.error_message == SELECTION_CHANGED

    app.sync.reconcile(profile.account, confirmed=True)
    assert finish(app, profile).state is SyncState.STOPPED, "comparison"
    # Nothing was deleted anywhere.
    assert files(local) == FOLDERS
    assert files(online) == FOLDERS

    # Folders left out are ignored on both sides from now on.
    (local / "Music" / "song.txt").unlink()
    (online / "notes.txt").write_text("changed online")
    (local / "Work" / "Old" / "draft.txt").write_text("changed here")
    (local / "Work" / "new.txt").write_text("new")
    assert run(app, profile).state is SyncState.STOPPED
    assert (online / "Music" / "song.txt").exists()
    assert (local / "notes.txt").read_text() == "notes"
    assert (online / "Work" / "Old" / "draft.txt").read_text() == "draft"
    assert (online / "Work" / "new.txt").read_text() == "new"  # chosen: synced


def test_names_that_look_like_patterns_match_only_themselves(
    app: Application,
) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    fill(app.online)
    (app.online / "Photos 2023").mkdir()
    (app.online / "Photos 2023" / "b.txt").write_text("other")
    (app.online / "ab").mkdir()
    (app.online / "ab" / "x.txt").write_text("other")
    profile = choose(app, profile, SelectiveSync.only(["Photos [2023]", "a*b"]))
    app.sync.reconcile(profile.account, confirmed=True)
    assert finish(app, profile).state is SyncState.STOPPED
    assert files(profile.account.sync_target.local_path) == {
        "Photos [2023]/a.txt": "photo",
        "a*b/odd.txt": "odd",
    }


@pytest.mark.parametrize(
    "direction", [SyncDirection.DOWNLOAD_ONLY, SyncDirection.UPLOAD_ONLY]
)
def test_one_way_copies_only_the_chosen_folders_at_once(
    app: Application, direction: SyncDirection
) -> None:
    profile = account(app, direction)
    source = (
        app.online
        if direction is SyncDirection.DOWNLOAD_ONLY
        else (profile.account.sync_target.local_path)
    )
    target = (
        profile.account.sync_target.local_path if source is app.online else (app.online)
    )
    fill(source)
    profile = choose(app, profile, SelectiveSync.everything_except("Music", "Work/Old"))
    # One-way runs never delete: no comparison to confirm.
    assert run(app, profile).state is SyncState.STOPPED
    assert files(target) == {
        "Work/report.txt": "report",
        "Photos [2023]/a.txt": "photo",
        "a*b/odd.txt": "odd",
        "notes.txt": "notes",
    }


def test_accounts_reconciled_before_selections_existed_go_on(
    app: Application,
) -> None:
    profile = account(app, SyncDirection.BIDIRECTIONAL)
    fill(profile.account.sync_target.local_path)
    app.sync.reconcile(profile.account, confirmed=True)
    assert finish(app, profile).state is SyncState.STOPPED
    marker = app.configs.workdir(profile.id) / RECONCILED_MARKER
    data = json.loads(marker.read_text())
    del data["filters"]  # as written before D29
    marker.write_text(json.dumps(data))
    assert run(app, profile).state is SyncState.STOPPED
