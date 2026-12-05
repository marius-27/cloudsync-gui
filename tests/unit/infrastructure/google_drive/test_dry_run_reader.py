"""Reading ``rclone … --dry-run`` (lines as rclone v1.76.0 prints them)."""

import pytest

from cloudsync_gui.domain.models import PreviewAction
from cloudsync_gui.infrastructure.providers.google_drive.output import DryRunReader

T = "2026/11/28 22:39:01 "


def read(towards: str | None, *lines: str) -> dict[PreviewAction, tuple[str, ...]]:
    reader = DryRunReader(towards)
    for line in lines:
        reader.feed(T + line)
    return reader.result().examples


def test_a_download() -> None:
    assert read(
        "local",
        "NOTICE: both.txt: Skipped move as --dry-run is set (size 5)",
        "NOTICE: both.txt: Skipped copy as --dry-run is set (size 10)",
        "NOTICE: dir/new: file.txt: Skipped copy as --dry-run is set (size 2)",
        "NOTICE: sub: Skipped set directory modification time as --dry-run is set",
    ) == {
        PreviewAction.REPLACE_LOCAL: ("both.txt",),
        PreviewAction.DOWNLOAD: ("both.txt", "dir/new: file.txt"),
    }


def test_an_upload() -> None:
    assert read(
        "online",
        "NOTICE: a.txt: Skipped copy as --dry-run is set (size 2)",
        "NOTICE: b.txt: Skipped delete as --dry-run is set (size 2)",
    ) == {PreviewAction.UPLOAD: ("a.txt",), PreviewAction.DELETE_ONLINE: ("b.txt",)}


def test_the_first_two_way_run() -> None:
    assert read(
        None,
        "NOTICE: - Path2    Resync is copying files to         - Path1",
        "NOTICE: remote-only.txt: Skipped copy as --dry-run is set (size 2)",
        "NOTICE: - Path1    Resync is copying files to         - Path2",
        "NOTICE: local-only.txt: Skipped copy as --dry-run is set (size 2)",
    ) == {
        PreviewAction.DOWNLOAD: ("remote-only.txt",),
        PreviewAction.UPLOAD: ("local-only.txt",),
    }


def test_a_regular_two_way_run() -> None:
    assert read(
        None,
        "NOTICE: - Path2             Queue copy to Path1                - l/keep.txt",
        "NOTICE: - Path2             Do queued copies to                - Path1",
        "NOTICE: keep.txt: Skipped move as --dry-run is set (size 2)",
        "NOTICE: keep.txt: Skipped copy as --dry-run is set (size 15)",
        "NOTICE: gone.txt: Skipped move into backup dir as --dry-run is set (size 2)",
        "NOTICE: - Path1             Do queued copies to                - Path2",
        "NOTICE: new.txt: Skipped copy as --dry-run is set (size 4)",
        "NOTICE: old.txt: Skipped delete as --dry-run is set (size 2)",
    ) == {
        PreviewAction.REPLACE_LOCAL: ("keep.txt",),
        PreviewAction.DOWNLOAD: ("keep.txt",),
        PreviewAction.DELETE_LOCAL: ("gone.txt",),
        PreviewAction.UPLOAD: ("new.txt",),
        PreviewAction.DELETE_ONLINE: ("old.txt",),
    }


def test_two_way_actions_before_any_heading_are_not_guessed() -> None:
    assert read(None, "NOTICE: x.txt: Skipped copy as --dry-run is set (size 2)") == {}


def test_an_unknown_direction_is_refused() -> None:
    with pytest.raises(ValueError, match="Unknown direction"):
        DryRunReader("sideways")
