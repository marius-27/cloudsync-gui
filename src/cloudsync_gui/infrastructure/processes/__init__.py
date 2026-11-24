"""Running external programs such as onedrive and rclone."""

from cloudsync_gui.infrastructure.processes.contract import (
    ExitStatus,
    FinishedCallback,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)
from cloudsync_gui.infrastructure.processes.qt_runner import (
    QtProcessHandle,
    QtProcessRunner,
)

__all__ = [
    "ExitStatus",
    "FinishedCallback",
    "ProcessHandle",
    "ProcessResult",
    "ProcessRunner",
    "ProcessSpec",
    "QtProcessHandle",
    "QtProcessRunner",
]
