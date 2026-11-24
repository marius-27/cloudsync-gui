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
from cloudsync_gui.infrastructure.providers.google_drive.capabilities import (
    MINIMUM_SUPPORTED_VERSION,
    RcloneCapabilities,
    probe_capabilities,
)

RCLONE_EXECUTABLE = "rclone"

type Locator = Callable[[str], Path | None]
type VersionReader = Callable[[Path], str | None]
type CapabilityProbe = Callable[[Path], RcloneCapabilities]


@dataclass(frozen=True, slots=True)
class RcloneDetection:
    """What was found: the user-facing summary and, if installed, the program."""

    info: EngineInfo
    executable: Path | None


def detect_rclone(
    *,
    locate: Locator = find_executable,
    read_version: VersionReader = read_version_output,
    probe: CapabilityProbe = probe_capabilities,
) -> RcloneDetection:
    """Look for rclone, check its version and the features the app needs.

    ``locate``, ``read_version`` and ``probe`` can be replaced in tests, so
    detection can be checked without rclone installed.
    """
    executable = locate(RCLONE_EXECUTABLE)
    if executable is None:
        return RcloneDetection(
            info=EngineInfo(name=RCLONE_EXECUTABLE, installed=False),
            executable=None,
        )

    output = read_version(executable)
    version = parse_version(output) if output else None
    new_enough = version is not None and version >= MINIMUM_SUPPORTED_VERSION
    # Probing features only makes sense for a version we could support.
    problem = probe(executable).problem if new_enough else None
    return RcloneDetection(
        info=EngineInfo(
            name=RCLONE_EXECUTABLE,
            installed=True,
            version=format_version(version) if version else None,
            supported=new_enough and problem is None,
            minimum_version=format_version(MINIMUM_SUPPORTED_VERSION),
            unsupported_reason=problem,
        ),
        executable=executable,
    )
