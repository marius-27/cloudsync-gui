"""Listing an account's cloud folders, to choose which ones to synchronize."""

from collections.abc import Callable
from pathlib import Path, PurePosixPath

from cloudsync_gui.application.errors import BrowsingNotSupportedError
from cloudsync_gui.application.synchronization.sync_service import ProviderResolver
from cloudsync_gui.domain.contracts import (
    BrowsingProvider,
    CancelListing,
    FolderListCallback,
)
from cloudsync_gui.domain.models import (
    CloudAccount,
    FolderListing,
    FolderListingFailure,
    merge_listings,
)

type LocalLister = Callable[
    [Path, PurePosixPath | None], FolderListing | FolderListingFailure
]
"""Lists the folders inside a folder of the account's local folder."""


def _no_local_folders(
    root: Path, folder: PurePosixPath | None
) -> FolderListing | FolderListingFailure:
    return FolderListingFailure("Folders on this computer are not listed.")


class FolderBrowsing:
    """The "browse cloud folders" use case (D27). Lists, never changes."""

    def __init__(
        self,
        resolve_provider: ProviderResolver,
        list_here: LocalLister = _no_local_folders,
    ) -> None:
        self._resolve_provider = resolve_provider
        self._list_here = list_here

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

    def list_both(
        self,
        account: CloudAccount,
        folder: PurePosixPath | None,
        on_done: FolderListCallback,
    ) -> CancelListing:
        """The folders on this computer and in the cloud together, each
        marked where it is missing (a selection applies to both sides).

        If one side cannot be listed (e.g. OneDrive before its first
        synchronization), the other side's folders come with a notice.
        Engines that cannot list cloud folders get the local ones only.
        """
        here = self._list_here(account.sync_target.local_path, folder)
        if not self.can_browse(account):
            on_done(
                merge_listings(
                    here,
                    FolderListingFailure(
                        "Only the folders on this computer can be shown."
                    ),
                )
            )
            return lambda: None
        return self.list_folders(
            account, folder, lambda online: on_done(merge_listings(here, online))
        )
