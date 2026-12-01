"""How far a running transfer is (stage 16), as the engines report it.

The rclone lines are those v1.76.0 printed with ``--stats 1s`` during a
real, bandwidth-limited copy between local folders.
"""

from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    SyncStatus,
    TransferProgress,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    ProgressReader,
    failure_detail,
)
from cloudsync_gui.presentation.labels import data_size, duration, progress_label
from cloudsync_gui.presentation.widgets import AccountCard
from tests.unit.infrastructure.google_drive.test_download import OK
from tests.unit.infrastructure.google_drive.test_provider import Harness as Google
from tests.unit.infrastructure.google_drive.test_two_way import reconciled
from tests.unit.infrastructure.onedrive.test_provider import Harness as OneDrive

BLOCK = """\
NOTICE:
Transferred:   	      672 KiB / 1.144 MiB, 57%, 383.995 KiB/s, ETA 1s
Checks:                 0 / 0, -, Listed 3
Transferred:            1 / 3, 33%
Elapsed time:         2.0s
Transferring:
 *              f1.bin: 57% / 390.625 KiB, 127.984 KiB/s, 1s"""


def feed(text: str) -> list[TransferProgress]:
    reader = ProgressReader()
    found = [reader.feed(line) for line in text.splitlines()]
    return [progress for progress in found if progress is not None]


def test_a_statistics_block() -> None:
    *_, last = feed(BLOCK)
    assert last == TransferProgress(
        files_done=1,
        files_total=3,
        bytes_done=672 * 1024,
        bytes_total=round(1.144 * 1024**2),
        bytes_per_second=round(383.995 * 1024),
        seconds_left=1,
    )
    assert last.percent == 57


@pytest.mark.parametrize(
    ("eta", "seconds"),
    [
        ("0s", 0),
        ("45s", 45),
        ("1m2s", 62),
        ("1h0m5s", 3605),
        ("2d1h", 176400),
        ("-", None),
    ],
)
def test_time_left(eta: str, seconds: int | None) -> None:
    line = f"Transferred:   	 1 MiB / 2 MiB, 50%, 1 MiB/s, ETA {eta}"
    (progress,) = feed(line)
    assert progress.seconds_left == seconds


def test_other_lines_change_nothing() -> None:
    assert feed("INFO  : f1.bin: Copied (new)\nChecks: 0 / 0, -") == []


def test_per_file_lines_never_explain_a_failure() -> None:
    lines = (
        "ERROR : f1.bin: Failed to copy: denied",
        "Transferring:",
        " *    f2.bin: 57% / 390.625 KiB, 127.984 KiB/s, 1s",
    )
    assert failure_detail(lines) == "ERROR : f1.bin: Failed to copy: denied"
    assert failure_detail(lines[1:]) == ""


@pytest.mark.parametrize(
    ("progress", "percent"),
    [
        (TransferProgress(), None),
        (TransferProgress(files_done=4), None),
        (TransferProgress(files_done=1, files_total=4), 25),
        (
            TransferProgress(
                bytes_done=50, bytes_total=200, files_done=0, files_total=1
            ),
            25,
        ),
        (TransferProgress(bytes_done=5, bytes_total=0), None),
    ],
)
def test_percent(progress: TransferProgress, percent: int | None) -> None:
    assert progress.percent == percent


def test_google_reports_progress_then_its_end(tmp_path: Path) -> None:
    google = Google(tmp_path)
    reported: list[tuple[AccountId, TransferProgress | None]] = []

    def report(account_id: AccountId, progress: TransferProgress | None) -> None:
        reported.append((account_id, progress))

    google.provider._on_progress = report
    account = reconciled(google)
    google.provider.sync_now(account)
    for line in BLOCK.splitlines():
        google.runner.last.emit(line, OutputStream.STDERR)
    google.runner.last.finish(OK)
    assert [p for _, p in reported][-1] is None
    progresses = [p for _, p in reported if p is not None]
    assert progresses[-1].files_done == 1
    assert {account_id for account_id, _ in reported} == {account.id}


def test_onedrive_reports_items_done(tmp_path: Path) -> None:
    onedrive = OneDrive(tmp_path)
    reported: list[TransferProgress | None] = []
    onedrive.provider._on_progress = lambda _id, p: reported.append(p)
    onedrive.sign_in()
    onedrive.provider.start_sync(onedrive.account)
    run = onedrive.runner.last
    run.emit("Starting a sync with Microsoft OneDrive")
    run.emit("Uploading new file: ./a.txt ... done")
    run.emit("Downloading file: ./b.txt ... done")
    run.emit("Uploading new file: ./c.txt ... failed!")
    run.emit("Sync with Microsoft OneDrive is complete")
    assert reported == [
        TransferProgress(files_done=1),
        TransferProgress(files_done=2),
        None,
    ]
    run.finish(ProcessResult(exit_status=ExitStatus.CRASHED))
    assert reported[-1] is None


def test_labels(qapp: QCoreApplication) -> None:
    assert duration(45) == "45 s"
    assert duration(170) == "3 min"
    assert duration(7500) == "2 h 5 min"
    sized = TransferProgress(
        bytes_done=1024, bytes_total=4096, bytes_per_second=512, seconds_left=6
    )
    assert progress_label(sized) == (
        f"{data_size(1024)} of {data_size(4096)} · {data_size(512)}/s · about 6 s left"
    )
    assert progress_label(TransferProgress(files_done=2, files_total=5)) == (
        "2 of 5 file(s)"
    )
    assert progress_label(TransferProgress(files_done=3)) == "3 item(s) done so far"
    assert progress_label(TransferProgress()) == "Working…"


def test_the_card_bar(qtbot: QtBot, google_account: CloudAccount) -> None:
    card = AccountCard(google_account, SyncStatus(account_id=google_account.id))
    qtbot.addWidget(card)
    assert card.progress_bar.isHidden() and card.progress_label.isHidden()
    card.set_progress(TransferProgress(bytes_done=1, bytes_total=4))
    assert not card.progress_bar.isHidden()
    assert (card.progress_bar.maximum(), card.progress_bar.value()) == (100, 25)
    card.set_progress(TransferProgress(files_done=2))
    assert card.progress_bar.maximum() == 0  # busy: no known end
    assert card.progress_label.text() == "2 item(s) done so far"
    card.set_progress(None)
    assert card.progress_bar.isHidden()
