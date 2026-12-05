"""Transfer statistics from real rclone runs (stage 16).

The download tests' stand-in for Google Drive: a local folder.
"""

from pathlib import Path

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import SyncDirection, TransferSummary
from tests.integration.test_google_drive_download import Setup, pytestmark
from tests.integration.test_google_drive_two_way import reconciled

__all__ = ["pytestmark"]


def test_a_download(qapp: QCoreApplication, tmp_path: Path) -> None:
    setup = Setup(tmp_path, SyncDirection.DOWNLOAD_ONLY)
    setup.remote.mkdir()
    setup.local.mkdir()
    (setup.remote / "a.txt").write_text("12345")
    (setup.remote / "b.txt").write_text("123")
    setup.run()
    assert setup.status().last_transfers == TransferSummary(
        downloaded=2, bytes_transferred=8
    )


def test_a_two_way_run(qapp: QCoreApplication, tmp_path: Path) -> None:
    setup = reconciled(tmp_path)
    (setup.local / "new-here.txt").write_text("1234")
    (setup.remote / "new-online.txt").write_text("12")
    (setup.remote / "file1.txt").unlink()
    setup.run()
    assert setup.status().last_transfers == TransferSummary(
        uploaded=1, downloaded=1, deleted_locally=1, bytes_transferred=6
    )
