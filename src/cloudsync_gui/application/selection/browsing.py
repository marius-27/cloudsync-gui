"""Listing an account's cloud folders, to choose which ones to synchronize."""

from pathlib import PurePosixPath

from cloudsync_gui.application.errors import BrowsingNotSupportedError
from cloudsync_gui.application.synchronization.sync_service import ProviderResolver
from cloudsync_gui.domain.contracts import (
    BrowsingProvider,
    CancelListing,
    FolderListCallback,
)
from cloudsync_gui.domain.models import CloudAccount


class FolderBrowsing:
    """The "browse cloud folders" use case (D27). Lists, never changes."""

    def __init__(self, resolve_provider: ProviderResolver) -> None:
        self._resolve_provider = resolve_provider

    def can_browse(self, account: CloudAccount) -> bool:
        return isinstance(self._resolve_provider(account.provider), BrowsingProvider)

    def list_folders(
        self,
        account: CloudAccount,
        folder: PurePosixPath | None,
        on_done: FolderListCallback,
    ) -> CancelListing:
        """List the folders directly inside ``folder`` (None: the account's
        synchronized cloud folder). See :class:`BrowsingProvider`.

        Raises:
            BrowsingNotSupportedError: The engine cannot list folders.
        """
        provider = self._resolve_provider(account.provider)
        if not isinstance(provider, BrowsingProvider):
            raise BrowsingNotSupportedError(
                f"The cloud folders of '{account.display_name}' cannot be listed."
            )
        return provider.list_folders(account, folder, on_done)
