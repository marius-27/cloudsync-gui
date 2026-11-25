"""Removing a OneDrive account's data from this computer."""

from cloudsync_gui.application.accounts import AccountDataCleanup
from cloudsync_gui.domain.models import CloudAccount
from cloudsync_gui.infrastructure.providers.onedrive.config import OneDriveConfigStore

MANAGE_ACCESS_URL = "https://account.live.com/consent/Manage"
"""Where a personal Microsoft account lists and removes app permissions.

The OneDrive client has no way to revoke its own access, so the user is
pointed here instead (work or school accounts: https://myapps.microsoft.com).
"""


class OneDriveAccountCleanup(AccountDataCleanup):
    """Deletes the account's ``--confdir``: token, config and sync database."""

    def __init__(self, config_store: OneDriveConfigStore) -> None:
        self._config_store = config_store

    def remove_account_data(self, account: CloudAccount) -> None:
        self._config_store.remove(account.id)
