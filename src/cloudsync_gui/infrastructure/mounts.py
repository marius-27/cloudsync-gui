"""Which mounted filesystem a path is on (Linux ``/proc/self/mountinfo``).

Used to notice a drive that is not mounted: its mount point may still be
there as an empty folder on the system's own disk, which would otherwise
receive a whole download, or make a two-way run see every file deleted.
"""

from collections.abc import Callable
from pathlib import Path

MOUNTINFO = Path("/proc/self/mountinfo")

type MountFinder = Callable[[Path], Path]
"""The mount point of the filesystem a (resolved) path is on."""


def _unescape(field: str) -> str:
    r"""mountinfo writes space, tab, newline and backslash as ``\040`` etc."""
    result: list[str] = []
    index = 0
    while index < len(field):
        if field[index] == "\\" and field[index + 1 : index + 4].isdigit():
            result.append(chr(int(field[index + 1 : index + 4], 8)))
            index += 4
        else:
            result.append(field[index])
            index += 1
    return "".join(result)


def parse_mount_points(mountinfo: str) -> list[Path]:
    """The mount points listed in a ``mountinfo`` text (5th field)."""
    points: list[Path] = []
    for line in mountinfo.splitlines():
        fields = line.split(" ")
        if len(fields) > 4:
            points.append(Path(_unescape(fields[4])))
    return points


def mount_point_in(path: Path, mount_points: list[Path]) -> Path:
    """The deepest of ``mount_points`` holding ``path``."""
    holding = [
        point for point in mount_points if path == point or path.is_relative_to(point)
    ]
    return max(holding, key=lambda point: len(point.parts), default=Path(path.anchor))


def mount_point_of(path: Path) -> Path:
    """The mount point of the filesystem ``path`` is on, right now.

    ``path`` should have its symbolic links resolved; it need not exist.
    """
    try:
        text = MOUNTINFO.read_text()
    except OSError:
        return Path(path.anchor)
    return mount_point_in(path, parse_mount_points(text))
