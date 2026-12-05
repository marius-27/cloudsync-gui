"""Unfinished downloads left behind by an rclone that was killed (D36).

rclone downloads into ``<name>.<8 hex digits>.partial`` beside the file and
renames it once complete. Asked to stop, it removes that file itself; killed
(after its grace period, by the system, or with the whole application), it
leaves it. Checked with rclone v1.76.0: the next run then sees a new local
file, and a two-way run uploads it, half a file under an odd name, unless
the same download happens to be repeated and replaces it. So the
application notes when an rclone of the account is running, and after one
that did not end by itself, sets the partial files it left aside before
anything else runs. They are moved, never deleted.
"""

import json
import logging
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from cloudsync_gui.infrastructure.permissions import write_private_file
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult

_log = logging.getLogger(__name__)

RUN_MARKER_NAME = "cloudsync-run-in-progress"
"""In the account's configuration directory while its rclone runs."""

PARTIAL_NAME = re.compile(r"\.[0-9a-f]{8}\.partial\Z")
"""rclone's name for a download in progress (default ``--partial-suffix``)."""


def mark_run_started(state_dir: Path, local_folder: Path) -> None:
    """Note that an rclone working on ``local_folder`` is about to start.

    Raises:
        OSError: The note could not be written.
    """
    write_private_file(
        state_dir / RUN_MARKER_NAME, json.dumps({"local_folder": str(local_folder)})
    )


def mark_run_ended(state_dir: Path) -> None:
    """The run ended by itself: whatever it wrote, it finished or removed."""
    (state_dir / RUN_MARKER_NAME).unlink(missing_ok=True)


@dataclass(frozen=True, slots=True)
class InterruptedRun:
    """An rclone of the account that never ended by itself."""

    local_folder: Path | None
    """The folder it worked on; None if the note could not be read."""


def interrupted_run(state_dir: Path) -> InterruptedRun | None:
    """The run that never ended by itself, if there was one."""
    marker = state_dir / RUN_MARKER_NAME
    try:
        text = marker.read_text()
    except FileNotFoundError:
        return None
    except OSError as error:
        _log.warning("Could not read %s: %s", marker, error)
        return InterruptedRun(None)
    try:
        folder = json.loads(text)["local_folder"]
    except ValueError, KeyError, TypeError:
        return InterruptedRun(None)
    return InterruptedRun(Path(folder) if isinstance(folder, str) else None)


def ended_by_itself(result: ProcessResult) -> bool:
    """Whether rclone ended on its own, cleaning up after itself.

    A process stopped on request exits with a code; one killed after its
    grace period has none. One that never started wrote nothing.
    """
    if result.exit_status is ExitStatus.STOPPED:
        return result.exit_code is not None
    return result.exit_status is not ExitStatus.CRASHED


def set_aside_partials(local_folder: Path, backup_dir: Path) -> list[Path]:
    """Move rclone's unfinished downloads out of ``local_folder``.

    Each keeps its place relative to the folder inside ``backup_dir``.
    Links are neither followed nor moved. Returns where they went.

    Raises:
        OSError: A file could not be moved; those before it were.
    """
    moved: list[Path] = []
    for directory, _, files in os.walk(local_folder):
        for name in files:
            if not PARTIAL_NAME.search(name):
                continue
            source = Path(directory) / name
            if source.is_symlink() or not source.is_file():
                continue
            target = backup_dir / source.relative_to(local_folder)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(source, target)
            moved.append(target)
    if moved:
        _log.warning(
            "Moved %d unfinished download(s) left by an interrupted run to %s",
            len(moved),
            backup_dir,
        )
    return moved
