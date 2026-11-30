"""Use cases that protect the user's files from risky synchronizations."""

from cloudsync_gui.application.safety.config_backups import BackUp, no_backup
from cloudsync_gui.application.safety.empty_folders import (
    EmptyFolderGuard,
    FolderHistory,
)

__all__ = ["BackUp", "EmptyFolderGuard", "FolderHistory", "no_backup"]
