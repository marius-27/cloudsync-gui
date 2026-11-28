"""Noticing local changes, so they are sent before the next regular run."""

from pathlib import Path
from typing import Protocol

from cloudsync_gui.domain.models import AccountId


class LocalChangeWatcher(Protocol):
    """Watches account folders and reports when something changed in them.

    A change anywhere inside the folder counts, subfolders created later
    included. The report names the account (the engine compares the whole
    folder anyway) and whether the change was surely the user's, i.e. not
    the engine's own writes. Reports arrive on the application's event loop.
    """

    def watch(self, account_id: AccountId, folder: Path) -> bool:
        """Start reporting changes in ``folder`` for the account.

        Watching an account again with another folder replaces the old one.

        Returns:
            False when the folder cannot be watched (missing, unreadable,
            system limit reached); the reason is logged. The account is then
            only synchronized at its interval.
        """
        ...

    def unwatch(self, account_id: AccountId) -> None:
        """Stop reporting changes for the account; nothing if not watched."""
        ...
