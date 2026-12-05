"""Progress of a real, slowed-down rclone transfer (stage 16)."""

import os
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import SyncDirection, TransferProgress
from tests.integration.test_google_drive_download import Setup, pytestmark

__all__ = ["pytestmark"]


def test_a_slow_download_reports_progress(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    setup = Setup(tmp_path, SyncDirection.DOWNLOAD_ONLY)
    setup.remote.mkdir()
    setup.local.mkdir()
    for number in range(3):
        (setup.remote / f"f{number}.bin").write_bytes(os.urandom(300_000))
    # About four seconds at 200 KiB/s: at least one two-second report.
    setup.extra.write_text("--bwlimit 200k")
    reported: list[TransferProgress | None] = []
    setup.provider._on_progress = lambda _id, progress: reported.append(progress)

    setup.run()

    assert reported[-1] is None
    during = [p for p in reported if p is not None]
    assert during, "no progress was reported"
    first = during[0]
    # 900 000 bytes, as rclone rounds them (878.906 KiB).
    assert first.bytes_total is not None and abs(first.bytes_total - 900_000) < 1024
    assert first.percent is not None and first.percent < 100
    summary = setup.status().last_transfers
    assert summary is not None and summary.downloaded == 3
