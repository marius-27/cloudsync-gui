"""What a run carried, and how far a running transfer is."""

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import TransferProgress, TransferSummary

COUNTS = ("uploaded", "downloaded", "deleted_locally", "deleted_online")


def test_a_run_that_changed_nothing_is_empty() -> None:
    summary = TransferSummary()
    assert summary.is_empty
    assert summary.bytes_transferred is None  # unknown, not zero


@pytest.mark.parametrize("count", COUNTS)
def test_any_file_carried_or_deleted_makes_it_not_empty(count: str) -> None:
    assert not TransferSummary(**{count: 1}).is_empty


def test_bytes_alone_do_not_count_as_a_change() -> None:
    """rclone may report bytes of a file it then did not finish."""
    assert TransferSummary(bytes_transferred=10).is_empty


@pytest.mark.parametrize("count", COUNTS)
@pytest.mark.parametrize("value", [-1, True, 1.5, "1", None])
def test_counts_are_whole_numbers_from_zero(count: str, value: object) -> None:
    with pytest.raises(DomainValidationError, match=count):
        TransferSummary(**{count: value})  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [-1, True, 1.5, "1"])
def test_bytes_are_a_size_when_known(value: object) -> None:
    with pytest.raises(DomainValidationError, match="bytes_transferred"):
        TransferSummary(bytes_transferred=value)  # type: ignore[arg-type]


def test_zero_bytes_is_a_known_size() -> None:
    assert TransferSummary(bytes_transferred=0).bytes_transferred == 0


@pytest.mark.parametrize(
    ("progress", "percent"),
    [
        (TransferProgress(), None),
        (TransferProgress(bytes_done=25, bytes_total=100), 25),
        (TransferProgress(bytes_done=1, bytes_total=3), 33),  # rounded down
        (TransferProgress(bytes_done=150, bytes_total=100), 100),
        (TransferProgress(files_done=1, files_total=4), 25),
        (TransferProgress(files_done=9, files_total=4), 100),
        # Sizes come first: one big file of four is not a quarter of the work.
        (
            TransferProgress(
                bytes_done=90, bytes_total=100, files_done=1, files_total=4
            ),
            90,
        ),
        # Without a known end there is no percentage, not 0 %.
        (TransferProgress(bytes_done=5, bytes_total=0), None),
        (TransferProgress(bytes_done=5), None),
        (TransferProgress(bytes_total=100), None),
        (TransferProgress(files_done=0, files_total=0), None),
        (TransferProgress(files_total=4), None),
        # An unknown size does not hide a known file count.
        (TransferProgress(bytes_total=0, files_done=2, files_total=4), 50),
        (TransferProgress(bytes_total=100, files_done=2, files_total=4), 50),
    ],
)
def test_percent(progress: TransferProgress, percent: int | None) -> None:
    assert progress.percent == percent


def test_zero_done_is_zero_percent() -> None:
    assert TransferProgress(bytes_done=0, bytes_total=100).percent == 0
