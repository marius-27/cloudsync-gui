"""Detects whether the OneDrive client is installed, and which version (FR-02)."""

import os
import signal
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cloudsync_gui.domain.models import EngineInfo
from cloudsync_gui.infrastructure.processes import find_executable
from cloudsync_gui.infrastructure.providers.onedrive.versions import (
    MINIMUM_SUPPORTED_VERSION,
    format_version,
    is_supported,
    parse_version,
)

ONEDRIVE_EXECUTABLE = "onedrive"
"""Program name of the abraunegg OneDrive Client for Linux."""

VERSION_TIMEOUT_SECONDS = 5.0

type Locator = Callable[[str], Path | None]
type VersionReader = Callable[[Path], str | None]


@dataclass(frozen=True, slots=True)
class ClientDetection:
    """What was found: the user-facing summary and, if installed, the program."""

    info: EngineInfo
    executable: Path | None


def read_version_output(program: Path) -> str | None:
    """Run ``program --version`` and return its first output line.

    This is one of the few places that waits for a process: ``--version``
    returns within milliseconds, and the result is needed before anything
    else can happen. Long-running sync processes go through the
    non-blocking ``ProcessRunner`` instead. Arguments are still passed as a
    list, never through a shell.

    Returns None if the program cannot be run, fails, hangs, or prints nothing.
    """
    try:
        process = subprocess.Popen(
            [str(program), "--version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            # A separate process group lets a hung program be killed together
            # with any child it started, so nothing is left behind.
            start_new_session=True,
        )
    except OSError:
        return None
    try:
        stdout, _ = process.communicate(timeout=VERSION_TIMEOUT_SECONDS)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return None
    if process.returncode != 0:
        return None
    lines = stdout.strip().splitlines()
    return lines[0].strip() if lines else None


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
