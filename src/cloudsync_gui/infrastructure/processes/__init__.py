"""Running external programs such as onedrive and rclone."""

from cloudsync_gui.infrastructure.processes.contract import (
    ExitStatus,
    FinishedCallback,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)

__all__ = [
    "ExitStatus",
    "FinishedCallback",
    "ProcessHandle",
    "ProcessResult",
    "ProcessRunner",
    "ProcessSpec",
]
