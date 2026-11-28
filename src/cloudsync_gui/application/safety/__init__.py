"""Use cases that protect the user's files from risky synchronizations."""

from cloudsync_gui.application.safety.empty_folders import (
    EmptyFolderGuard,
    FolderHistory,
)

__all__ = ["EmptyFolderGuard", "FolderHistory"]
