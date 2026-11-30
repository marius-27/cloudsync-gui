"""Noticing a local folder emptied since the last synchronization (FR-07).

A two-way run takes every file missing from the local folder for a file the
user deleted, and deletes it online too. If the folder held files at the
last successful run and has none now, it is far more likely that they were
lost (deleted by mistake, moved away, a drive not mounted in its place)
than that the user wants the whole cloud emptied. The engines' own limits
do not always catch it: the OneDrive client only stops above 1000 items.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Protocol

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    SyncDirection,
    SyncStatus,
)

_log = logging.getLogger(__name__)

type FileFinder = Callable[[Path], bool]
"""Whether a folder holds at least one file, in any of its subfolders."""
type AccountLookup = Callable[[AccountId], CloudAccount | None]


class FolderHistory(Protocol):
    """Remembers, across restarts, whether each account's folder had files."""

    def had_files(self, account_id: AccountId) -> bool: ...

    def remember(self, account_id: AccountId, *, has_files: bool) -> None: ...


class EmptyFolderGuard:
    """Refuses two-way runs of a folder emptied since the last good run."""

    def __init__(
        self, history: FolderHistory, has_files: FileFinder, accounts: AccountLookup
    ) -> None:
        self._history = history
        self._has_files = has_files
        self._accounts = accounts
        self._last_sync: dict[AccountId, datetime] = {}

    def problem(self, account: CloudAccount) -> str | None:
        """Why the account's next run should not go ahead, if it should not.

        Only two-way runs propagate local deletions; one-way runs never
        delete online. A missing folder is reported by the folder check.
        """
        target = account.sync_target
        if target.direction is not SyncDirection.BIDIRECTIONAL:
            return None
        folder = target.local_path
        if not folder.is_dir() or not self._history.had_files(account.id):
            return None
        if self._has_files(folder):
            return None
        return (
            f"The folder {folder} is empty, but it held files at the last "
            "synchronization. Synchronizing now would delete them online too. "
            "Were they deleted by mistake, moved, or is a drive not mounted?"
        )

    def accept_empty(self, account: CloudAccount) -> None:
        """The user emptied the folder on purpose: the next run may go."""
        _log.warning("Empty folder of %s accepted by the user", account.id)
        self._history.remember(account.id, has_files=False)

    def on_status(self, status: SyncStatus) -> None:
        """After each successful run, remember whether the folder had files."""
        finished = status.last_sync_at
        if finished is None or self._last_sync.get(status.account_id) == finished:
            return
        self._last_sync[status.account_id] = finished
        account = self._accounts(status.account_id)
        if account is None:
            return
        folder = account.sync_target.local_path
        if folder.is_dir():
            self._history.remember(account.id, has_files=self._has_files(folder))
