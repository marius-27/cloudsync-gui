"""Google Drive uploads with the real rclone engine, but no Google account.

Uses the same stand-in as the download tests: the account's ``gdrive``
remote is swapped for a local folder playing the part of Google Drive.
"""

from pathlib import Path

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import SyncDirection, SyncState
from tests.integration.test_google_drive_download import Setup, pytestmark

__all__ = ["pytestmark"]


def test_upload_adds_and_updates_but_never_deletes_online(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = Setup(tmp_path, SyncDirection.UPLOAD_ONLY)
    (setup.local / "sub").mkdir(parents=True)
    (setup.local / "report.txt").write_text("my new version")
    (setup.local / "sub" / "photo.jpg").write_text("local photo")
    setup.remote.mkdir()
    (setup.remote / "report.txt").write_text("older online version")
    (setup.remote / "online-only.txt").write_text("stays online")

    setup.run()

    status = setup.status()
    assert status.state is SyncState.STOPPED, status.error_message
    assert status.last_sync_at is not None
    assert (setup.remote / "report.txt").read_text() == "my new version"
    assert (setup.remote / "sub" / "photo.jpg").read_text() == "local photo"
    assert (setup.remote / "online-only.txt").read_text() == "stays online"
    # Nothing local changes, and no local backups are made for uploads.
    assert (setup.local / "report.txt").read_text() == "my new version"
    assert not (setup.local / "online-only.txt").exists()
    assert not setup.backups.exists()

    # A file deleted locally stays online.
    (setup.local / "sub" / "photo.jpg").unlink()
    setup.run()
    assert setup.status().state is SyncState.STOPPED
    assert (setup.remote / "sub" / "photo.jpg").read_text() == "local photo"


def test_missing_local_folder_uploads_nothing(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = Setup(tmp_path, SyncDirection.UPLOAD_ONLY)
    setup.remote.mkdir()
    (setup.remote / "keep.txt").write_text("online")

    setup.run()

    status = setup.status()
    assert status.state is SyncState.ERROR
    assert status.error_message == (
        f"The local folder {setup.local} does not exist or is not available."
    )
    assert [p.name for p in setup.remote.iterdir()] == ["keep.txt"]
