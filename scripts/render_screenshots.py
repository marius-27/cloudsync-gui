"""Render the README screenshots from the application's real widgets.

The accounts, statuses, storage figures and activity are example data; no
account, engine or network is used. Run in a graphical session so that the
desktop's style is used, from the project root:

    uv run python scripts/render_screenshots.py assets/screenshots
"""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.domain.models.activity import ActivityEvent
from cloudsync_gui.domain.models.storage import (
    AccountStorage,
    LocalUsage,
    StorageResult,
    StorageUsage,
)
from cloudsync_gui.domain.models.transfers import TransferProgress, TransferSummary
from cloudsync_gui.presentation.views import MainWindow
from cloudsync_gui.presentation.views.pages import Page

out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
home = Path("/home/user")
now = datetime(2026, 12, 5, 10, 30, tzinfo=UTC)
GiB, MiB = 1024**3, 1024**2

onedrive = CloudAccount(
    id=AccountId("onedrive-example"),
    display_name="Personal OneDrive",
    provider=ProviderType.ONEDRIVE,
    sync_target=SyncTarget(
        local_path=home / "OneDrive",
        remote_path=PurePosixPath("/"),
        direction=SyncDirection.BIDIRECTIONAL,
    ),
)
google = CloudAccount(
    id=AccountId("google-example"),
    display_name="Work Drive",
    provider=ProviderType.GOOGLE_DRIVE,
    sync_target=SyncTarget(
        local_path=home / "GoogleDrive",
        remote_path=PurePosixPath("/"),
        direction=SyncDirection.UPLOAD_ONLY,
    ),
)
profiles = [
    AccountProfile(account=a, created_at=now - timedelta(days=3))
    for a in (onedrive, google)
]
events = [
    ActivityEvent(
        occurred_at=now - timedelta(minutes=m),
        account_id=a.id,
        provider=a.provider,
        kind=k,
        message=msg,
    )
    for m, a, k, msg in [
        (2, google, "sync.started", "Synchronization started"),
        (
            9,
            onedrive,
            "sync.completed",
            "Synchronization completed: 12 uploaded, 3 downloaded, "
            "0 deleted locally, 0 deleted online",
        ),
        (11, onedrive, "sync.started", "Synchronization started"),
        (
            40,
            google,
            "sync.completed",
            "Synchronization completed: 1000 uploaded, 0 downloaded, "
            "0 deleted locally, 0 deleted online, 4608492 bytes transferred",
        ),
        (79, google, "sync.started", "Synchronization started"),
    ]
]

app = QApplication(sys.argv)
window = MainWindow(
    list_accounts=lambda: profiles,
    load_history=lambda provider, done: done(
        [e for e in events if provider is None or e.provider is provider]
    ),
)
window.resize(1000, 620)
window.show()
window.show_status(
    SyncStatus(
        account_id=onedrive.id,
        state=SyncState.IDLE,
        last_sync_at=now - timedelta(minutes=9),
        last_transfers=TransferSummary(uploaded=12, downloaded=3),
    )
)
window.show_status(SyncStatus(account_id=google.id, state=SyncState.SYNCING))
window.show_progress(
    google.id,
    TransferProgress(
        files_done=615,
        files_total=1000,
        bytes_done=int(2.4 * MiB),
        bytes_total=int(3.9 * MiB),
        bytes_per_second=1400,
        seconds_left=1500,
    ),
)
window.show_storage(
    onedrive.id,
    AccountStorage(
        local=LocalUsage(
            used=int(3.2 * GiB), files=8412, free=250 * GiB, total=476 * GiB
        ),
        cloud=StorageResult(
            StorageUsage(total=5 * GiB, used=int(3.3 * GiB), free=int(1.7 * GiB))
        ),
    ),
)
window.show_storage(
    google.id,
    AccountStorage(
        local=LocalUsage(
            used=int(3.9 * MiB), files=1000, free=250 * GiB, total=476 * GiB
        ),
        cloud=StorageResult(
            StorageUsage(total=15 * GiB, used=int(2.1 * GiB), free=int(12.9 * GiB))
        ),
    ),
)


def shoot() -> None:
    window.grab().save(str(out / "dashboard.png"))
    window.resize(1250, 620)
    window.sidebar.setCurrentRow(Page.ACTIVITY)
    window.activity_page.refresh()
    QTimer.singleShot(300, activity)


def activity() -> None:
    window.grab().save(str(out / "activity.png"))
    app.quit()


QTimer.singleShot(800, shoot)
sys.exit(app.exec())
