"""Reading and comparing the version of an external program."""

import os
import re
import signal
import subprocess
from pathlib import Path

type Version = tuple[int, int, int]
"""``(major, minor, patch)``; tuples compare numerically, so 2.10 > 2.9."""

VERSION_TIMEOUT_SECONDS = 5.0


_VERSION_PATTERN = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def parse_version(text: str) -> Version | None:
    """Extract ``(major, minor, patch)`` from text such as ``rclone v1.76.0``.

    Extra text around the number, as in distribution builds like
    ``v2.5.12-1-g1a2b3c4``, is ignored. Returns None if no version is found.
    """
    match = _VERSION_PATTERN.search(text)
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def format_version(version: Version) -> str:
    """Show a version the way the engines do, e.g. ``v2.5.0``."""
    return "v" + ".".join(str(part) for part in version)


def read_program_output(
    program: Path,
    *arguments: str,
    timeout: float | None = None,
) -> str | None:
    """Run a short informational command and return its standard output.

    Meant for commands that answer within milliseconds, such as
    ``--version`` or ``--help``; long-running work goes through the
    non-blocking ``ProcessRunner`` instead. Arguments are passed as a list,
    never through a shell. A program that hangs is killed together with any
    child it started.

    Returns None if the program cannot be run, fails, or does not finish in
    time.
    """
    try:
        process = subprocess.Popen(
            [str(program), *arguments],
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
        stdout, _ = process.communicate(
            timeout=VERSION_TIMEOUT_SECONDS if timeout is None else timeout
        )
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.communicate()
        return None
    if process.returncode != 0:
        return None
    return stdout


def read_version_output(program: Path) -> str | None:
    """Run ``program --version`` and return its first output line.

    Returns None if the program cannot be run, fails, hangs, or prints nothing.
    """
    output = read_program_output(program, "--version")
    lines = output.strip().splitlines() if output else []
    return lines[0].strip() if lines else None
