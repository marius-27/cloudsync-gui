"""Detects whether rclone is installed, and which version (FR-02)."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cloudsync_gui.domain.models import EngineInfo
from cloudsync_gui.infrastructure.processes import find_executable
from cloudsync_gui.infrastructure.processes.versions import (
    format_version,
    parse_version,
    read_version_output,
)

RCLONE_EXECUTABLE = "rclone"

type Locator = Callable[[str], Path | None]
type VersionReader = Callable[[Path], str | None]


@dataclass(frozen=True, slots=True)
class RcloneDetection:
    """What was found: the user-facing summary and, if installed, the program."""

    info: EngineInfo
    executable: Path | None


def detect_rclone(
    *,
    locate: Locator = find_executable,
    read_version: VersionReader = read_version_output,
) -> RcloneDetection:
    """Look for rclone and ask it for its version.

    ``locate`` and ``read_version`` can be replaced in tests, so detection
    can be checked without rclone installed.
    """
    executable = locate(RCLONE_EXECUTABLE)
    if executable is None:
        return RcloneDetection(
            info=EngineInfo(name=RCLONE_EXECUTABLE, installed=False),
            executable=None,
        )

    output = read_version(executable)
    version = parse_version(output) if output else None
    return RcloneDetection(
        info=EngineInfo(
            name=RCLONE_EXECUTABLE,
            installed=True,
            version=format_version(version) if version else None,
        ),
        executable=executable,
    )
