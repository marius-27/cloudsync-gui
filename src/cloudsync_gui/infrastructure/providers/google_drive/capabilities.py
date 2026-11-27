"""Checks that the installed rclone can do what the application needs."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cloudsync_gui.infrastructure.processes.versions import (
    Version,
    read_program_output,
)

MINIMUM_SUPPORTED_VERSION: Version = (1, 66, 0)
"""The oldest rclone version the application supports.

bisync was redesigned in v1.66 (snapshots, --backup-dir1/2, Google Docs
support, size/modtime/checksum comparison), and the safety options the
application relies on are documented from that release on.
"""

DRIVE_BACKEND = "drive"

REQUIRED_BISYNC_OPTIONS: tuple[str, ...] = (
    "--resync",
    "--resync-mode",
    "--dry-run",
    "--check-access",
    "--max-delete",
    "--resilient",
    "--recover",
    "--max-lock",
    "--conflict-resolve",
    "--conflict-loser",
    "--conflict-suffix",
    "--compare",
    "--backup-dir1",
    "--backup-dir2",
    "--workdir",
)
"""bisync options the application uses for safe two-way synchronization."""

type HelpReader = Callable[[Path, tuple[str, ...]], str | None]


@dataclass(frozen=True, slots=True)
class RcloneCapabilities:
    """What a specific rclone build offers."""

    has_drive_backend: bool
    missing_bisync_options: tuple[str, ...]

    @property
    def problem(self) -> str | None:
        """A user-facing explanation if something is missing, else None."""
        if not self.has_drive_backend:
            return "This rclone build has no Google Drive backend."
        if self.missing_bisync_options:
            missing = ", ".join(self.missing_bisync_options)
            return f"This rclone build's bisync lacks required options: {missing}."
        return None


def read_help(program: Path, arguments: tuple[str, ...]) -> str | None:
    """Run ``program *arguments`` and return what it prints."""
    return read_program_output(program, *arguments)


def probe_capabilities(
    program: Path, *, read: HelpReader = read_help
) -> RcloneCapabilities:
    """Ask rclone which backends it has and which bisync options it knows.

    Checking the features directly also catches builds that report a new
    enough version but were compiled without parts the application needs.
    """
    backends = read(program, ("help", "backends")) or ""
    has_drive = any(
        line.split()[0] == DRIVE_BACKEND
        for line in backends.splitlines()
        if line.split()
    )

    bisync_help = read(program, ("bisync", "--help")) or ""
    known = set(bisync_help.replace(",", " ").split())
    missing = tuple(option for option in REQUIRED_BISYNC_OPTIONS if option not in known)
    return RcloneCapabilities(
        has_drive_backend=has_drive, missing_bisync_options=missing
    )
