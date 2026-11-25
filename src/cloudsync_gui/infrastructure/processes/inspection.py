"""The user's own running processes, read from /proc (Linux).

Used to notice engines this application did not start, or no longer
tracks: one left running after the application was killed (child processes
survive it), or the user's own engine set up outside the application.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

PROC_ROOT = Path("/proc")


@dataclass(frozen=True, slots=True)
class RunningProcess:
    pid: int
    executable: Path | None
    """What the kernel runs; None if it cannot be read."""
    arguments: tuple[str, ...]
    """The command line, starting with the program name as given."""

    @property
    def name(self) -> str:
        """The program's file name, from the executable or the command line."""
        if self.executable is not None:
            return self.executable.name
        return Path(self.arguments[0]).name if self.arguments else ""


type ProcessLister = Callable[[], list[RunningProcess]]


def list_processes(proc_root: Path = PROC_ROOT) -> list[RunningProcess]:
    """Every process of the current user that has a command line.

    Processes may end while they are read; they are simply skipped.
    """
    uid = os.getuid()
    processes: list[RunningProcess] = []
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            raw = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if not raw:
            continue  # Kernel threads and zombies have no command line.
        arguments = tuple(
            part.decode("utf-8", errors="replace")
            for part in raw.rstrip(b"\0").split(b"\0")
        )
        try:
            executable: Path | None = Path(os.readlink(entry / "exe"))
        except OSError:
            executable = None
        processes.append(RunningProcess(int(entry.name), executable, arguments))
    return processes
