"""Which mounted filesystem a path is on."""

from pathlib import Path

import pytest

from cloudsync_gui.infrastructure import mounts
from cloudsync_gui.infrastructure.mounts import (
    mount_point_in,
    mount_point_of,
    parse_mount_points,
)

MOUNTINFO = (
    "42 1 0:36 /@ / rw,noatime shared:1 - btrfs /dev/nvme0n1p2 rw\n"
    "60 42 0:40 /@home /home rw shared:2 - btrfs /dev/nvme0n1p2 rw\n"
    "70 42 0:50 / /run rw shared:3 - tmpfs tmpfs rw\n"
    "80 70 8:17 / /run/media/u/My\\040Disk rw - ext4 /dev/sdb1 rw\n"
    "90 42 8:33 / /mnt/data rw - ext4 /dev/sdc1 rw\n"
)
POINTS = parse_mount_points(MOUNTINFO)


def test_mount_points_are_read_with_their_spaces() -> None:
    assert [
        Path("/"),
        Path("/home"),
        Path("/run"),
        Path("/run/media/u/My Disk"),
        Path("/mnt/data"),
    ] == POINTS


@pytest.mark.parametrize(
    ("path", "mount"),
    [
        ("/home/u/Drive", "/home"),
        ("/run/media/u/My Disk/Drive", "/run/media/u/My Disk"),
        ("/run/media/u/Other/Drive", "/run"),  # that drive is not mounted
        ("/mnt/data", "/mnt/data"),
        ("/mnt/data2/Drive", "/"),  # a sibling name is not inside
        ("/srv/x", "/"),
    ],
)
def test_the_deepest_mount_holding_a_path(path: str, mount: str) -> None:
    assert mount_point_in(Path(path), POINTS) == Path(mount)


def test_this_computers_mounts_are_read() -> None:
    assert mount_point_of(Path("/")) == Path("/")
    assert mount_point_of(Path.home().resolve() / "x").is_absolute()


def test_without_mountinfo_everything_is_on_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mounts, "MOUNTINFO", tmp_path / "missing")
    assert mount_point_of(Path("/home/u")) == Path("/")
