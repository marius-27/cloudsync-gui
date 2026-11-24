"""Running external programs such as onedrive and rclone."""

from cloudsync_gui.infrastructure.processes.contract import (
    ExitStatus,
    FinishedCallback,
    OutputCallback,
    OutputLine,
    OutputStream,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)
from cloudsync_gui.infrastructure.processes.discovery import find_executable
from cloudsync_gui.infrastructure.processes.qt_runner import (
    LineSplitter,
    QtProcessHandle,
    QtProcessRunner,
)

__all__ = [
    "ExitStatus",
    "FinishedCallback",
    "LineSplitter",
    "OutputCallback",
    "OutputLine",
    "OutputStream",
    "ProcessHandle",
    "ProcessResult",
    "ProcessRunner",
    "ProcessSpec",
    "QtProcessHandle",
    "QtProcessRunner",
    "find_executable",
]
