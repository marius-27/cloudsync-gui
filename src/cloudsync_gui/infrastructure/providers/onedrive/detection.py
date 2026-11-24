"""Detects whether the OneDrive client is installed, and which version (FR-02)."""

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
from cloudsync_gui.infrastructure.providers.onedrive.versions import (
    MINIMUM_SUPPORTED_VERSION,
    is_supported,
)

ONEDRIVE_EXECUTABLE = "onedrive"
"""Program name of the abraunegg OneDrive Client for Linux."""


type Locator = Callable[[str], Path | None]
type VersionReader = Callable[[Path], str | None]


@dataclass(frozen=True, slots=True)
class ClientDetection:
    """What was found: the user-facing summary and, if installed, the program."""

    info: EngineInfo
    executable: Path | None


def detect_onedrive_client(
    *,
    locate: Locator = find_executable,
    read_version: VersionReader = read_version_output,
) -> ClientDetection:
    """Look for the OneDrive client, ask for its version and check it.

    ``locate`` and ``read_version`` can be replaced in tests, so detection
    can be checked without the real client installed.
    """
    executable = locate(ONEDRIVE_EXECUTABLE)
    if executable is None:
        return ClientDetection(
            info=EngineInfo(name=ONEDRIVE_EXECUTABLE, installed=False),
            executable=None,
        )

    output = read_version(executable)
    version = parse_version(output) if output else None
    return ClientDetection(
        info=EngineInfo(
            name=ONEDRIVE_EXECUTABLE,
            installed=True,
            version=format_version(version) if version else None,
            supported=is_supported(version),
            minimum_version=format_version(MINIMUM_SUPPORTED_VERSION),
        ),
        executable=executable,
    )
