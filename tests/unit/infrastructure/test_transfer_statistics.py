"""What each run carried and deleted (stage 16), from the engines' messages.

The rclone lines are those v1.76.0 printed with ``-v --stats-log-level
NOTICE`` in real runs between local folders; the OneDrive ones are the
client v2.5.12's messages (src/sync.d).
"""

from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import SyncState, TransferSummary
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    TRANSFER_LOG_OPTIONS,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    TransferReader,
    failure_detail,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import TransferCounter
from cloudsync_gui.presentation.labels import data_size, transfers_label
from tests.unit.infrastructure.google_drive.test_download import OK
from tests.unit.infrastructure.google_drive.test_provider import Harness as Google
from tests.unit.infrastructure.google_drive.test_two_way import reconciled
from tests.unit.infrastructure.onedrive.test_provider import Harness as OneDrive

BISYNC = """\
INFO  : - Path1             Queue copy to Path2                         - p2/k2
INFO  : - Path2             Queue copy to Path1                         - p1/down.bin
INFO  : - Path1             Queue delete                                - p1/k1
INFO  : - Path2             Do queued copies to                         - Path1
INFO  : down.bin: Copied (new)
INFO  : k1: Moved (server-side)
INFO  : k1: Moved into backup dir
INFO  : - Path1             Do queued copies to                         - Path2
INFO  : k9: Deleted
INFO  : - Path1             Do queued copies to                         - Path2
INFO  : up1.bin: Copied (new)
INFO  : up2.bin: Copied (new)
INFO  : k2: Copied (replaced existing)
INFO  : Bisync successful
NOTICE:
Transferred:   	    5.384 KiB / 5.384 KiB, 100%, 0 B/s, ETA -
Checks:                16 / 16, 100%, Listed 20
Deleted:                1 (files), 0 (dirs), 2 B (freed)
Transferred:            4 / 4, 100%
Elapsed time:         0.0s"""

RESYNC = """\
INFO  : - Path2             Resync is copying files to                  - Path1
INFO  : only-online.txt: Copied (new)
INFO  : - Path1             Resync is copying files to                  - Path2
INFO  : only-here.txt: Copied (new)
NOTICE:
Transferred:   	          5 B / 5 B, 100%, 0 B/s, ETA -
Transferred:            2 / 2, 100%"""

COPY = """\
INFO  : f2.bin: Copied (new)
INFO  : f1.bin: Copied (new)
INFO  : f3.bin: Copied (replaced existing)
INFO  : f3.bin: Moved (server-side) to: /backups/f3.bin
INFO  : f3.bin: Moved into backup dir
NOTICE:
Transferred:   	    4.395 KiB / 4.395 KiB, 100%, 0 B/s, ETA -
Transferred:            3 / 3, 100%"""


def read(text: str, towards: str | None) -> TransferSummary:
    reader = TransferReader(towards)
    for line in text.splitlines():
        reader.feed(line)
    return reader.result()


class TestRclone:
    def test_bisync_both_ways(self) -> None:
        assert read(BISYNC, None) == TransferSummary(
            uploaded=3,
            downloaded=1,
            deleted_locally=1,
            deleted_online=1,
            bytes_transferred=round(5.384 * 1024),
        )

    def test_resync(self) -> None:
        assert read(RESYNC, None) == TransferSummary(
            uploaded=1, downloaded=1, bytes_transferred=5
        )

    def test_one_way_copies(self) -> None:
        assert read(COPY, "local") == TransferSummary(
            downloaded=3, bytes_transferred=round(4.395 * 1024)
        )
        assert read(COPY, "online").uploaded == 3

    def test_the_last_statistics_count(self) -> None:
        text = (
            "Transferred:   	    1.000 MiB / 9.000 MiB, 11%, 1 MiB/s, ETA 8s\n"
            "Transferred:   	    9.000 MiB / 9.000 MiB, 100%, 1 MiB/s, ETA 0s"
        )
        assert read(text, "local").bytes_transferred == 9 * 1024**2

    def test_without_statistics_no_size(self) -> None:
        assert read("INFO  : a: Copied (new)", "online") == TransferSummary(uploaded=1)

    def test_unknown_direction(self) -> None:
        with pytest.raises(ValueError):
            TransferReader("sideways")


@pytest.mark.parametrize(
    ("lines", "detail"),
    [
        (
            (
                "ERROR : Bisync critical error: cannot find prior listings",
                "NOTICE: ",
                "Transferred:            0 / 0, -",
                "Elapsed time:         0.1s",
            ),
            "ERROR : Bisync critical error: cannot find prior listings",
        ),
        (
            ("NOTICE: Failed to bisync: boom", "INFO  : x"),
            "NOTICE: Failed to bisync: boom",
        ),
        (("something odd", "INFO  : chatter", "Elapsed time: 1s"), "something odd"),
        ((), ""),
    ],
)
def test_the_line_that_explains_a_failure(lines: tuple[str, ...], detail: str) -> None:
    assert failure_detail(lines) == detail


def test_only_transfers_log_their_files(tmp_path: Path) -> None:
    google = Google(tmp_path)
    account = reconciled(google)
    google.provider.sync_now(account)
    arguments = google.runner.last.spec.arguments
    before_command = arguments[: arguments.index("bisync")]
    assert before_command[-len(TRANSFER_LOG_OPTIONS) :] == TRANSFER_LOG_OPTIONS
    google.runner.last.finish(OK)
    google.provider.list_folders(account, None, lambda _: None)
    assert "-v" not in google.runner.last.spec.arguments


def test_a_google_run_reports_what_it_did(tmp_path: Path) -> None:
    google = Google(tmp_path)
    account = reconciled(google)
    google.provider.sync_now(account)
    for line in BISYNC.splitlines():
        google.runner.last.emit(line, OutputStream.STDERR)
    google.runner.last.finish(OK)
    status = google.provider.get_status(account)
    assert status.last_transfers is not None
    assert status.last_transfers.uploaded == 3


def test_a_failed_run_explains_itself_despite_statistics(tmp_path: Path) -> None:
    google = Google(tmp_path)
    account = reconciled(google)
    google.provider.sync_now(account)
    google.runner.last.finish(
        ProcessResult(
            exit_status=ExitStatus.NORMAL,
            exit_code=2,
            error_output=(
                "ERROR : f.txt: Failed to copy: permission denied",
                "NOTICE: ",
                "Elapsed time:         0.1s",
            ),
        )
    )
    message = google.provider.get_status(account).error_message or ""
    assert "permission denied" in message
    assert "Elapsed time" not in message


ONEDRIVE_LINES = [
    "Uploading new file: ./Docs/a.txt ... done",
    "Uploading modified file: ./b.txt ... done",
    "Uploading new file: ./c.txt ... failed!",
    "Downloading file: ./d.txt ... done",
    "Deleting local file: ./old.txt",
    "Deleting item from Microsoft OneDrive: ./gone.txt",
    "DRY-RUN: Deleting local file: ./x",
]


def test_onedrive_messages_are_counted() -> None:
    counter = TransferCounter()
    for line in ONEDRIVE_LINES:
        counter.feed(line)
    assert counter.counted
    assert counter.take() == TransferSummary(
        uploaded=2, downloaded=1, deleted_locally=1, deleted_online=1
    )
    assert not counter.counted  # counting starts again


def test_each_onedrive_cycle_reports_its_own(tmp_path: Path) -> None:
    onedrive = OneDrive(tmp_path)
    onedrive.sign_in()
    onedrive.provider.start_sync(onedrive.account)
    run = onedrive.runner.last
    run.emit("Starting a sync with Microsoft OneDrive")
    run.emit("Uploading new file: ./a.txt ... done")
    run.emit("Sync with Microsoft OneDrive is complete")
    assert onedrive.status().last_transfers == TransferSummary(uploaded=1)
    run.emit("Starting a sync with Microsoft OneDrive")
    run.emit("Sync with Microsoft OneDrive is complete")
    assert onedrive.status().last_transfers == TransferSummary()
    run.emit("Downloading file: ./b.txt ... done")  # then stopped mid-cycle
    onedrive.provider.stop_sync(onedrive.account)
    run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert onedrive.status().state is SyncState.STOPPED
    assert onedrive.status().last_transfers == TransferSummary(downloaded=1)


@pytest.mark.parametrize("bad", [-1, True, 1.5])
def test_counts_are_validated(bad: object) -> None:
    with pytest.raises(DomainValidationError):
        TransferSummary(uploaded=bad)  # type: ignore[arg-type]
    with pytest.raises(DomainValidationError):
        TransferSummary(bytes_transferred=bad)  # type: ignore[arg-type]


def test_the_card_line(qapp: QCoreApplication) -> None:
    assert transfers_label(TransferSummary()) == "Last run: nothing to change"
    summary = TransferSummary(
        uploaded=3, downloaded=1, deleted_online=2, bytes_transferred=5513
    )
    assert transfers_label(summary) == (
        f"Last run: 3 uploaded · 1 downloaded · 2 deleted online · {data_size(5513)}"
    )
