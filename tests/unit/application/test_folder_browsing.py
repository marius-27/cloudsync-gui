"""The "browse cloud folders" use case."""

from pathlib import PurePosixPath

import pytest

from cloudsync_gui.application.errors import BrowsingNotSupportedError
from cloudsync_gui.application.selection import FolderBrowsing
from cloudsync_gui.domain.contracts import (
    BrowsingProvider,
    CancelListing,
    FolderListCallback,
)
from cloudsync_gui.domain.models import CloudAccount, FolderListing, ProviderType
from tests.fakes import FakeProvider


class FakeBrowsingProvider(FakeProvider, BrowsingProvider):
    def list_folders(
        self,
        account: CloudAccount,
        folder: PurePosixPath | None,
        on_done: FolderListCallback,
    ) -> CancelListing:
        on_done(FolderListing(folder, ("Work",)))
        return lambda: None


def test_lists_through_the_accounts_provider(google_account: CloudAccount) -> None:
    browsing = FolderBrowsing(lambda _: FakeBrowsingProvider(ProviderType.GOOGLE_DRIVE))
    results: list[object] = []
    assert browsing.can_browse(google_account)
    browsing.list_folders(google_account, PurePosixPath("A"), results.append)
    assert results == [FolderListing(PurePosixPath("A"), ("Work",))]


def test_engines_that_cannot_list_are_refused(google_account: CloudAccount) -> None:
    browsing = FolderBrowsing(lambda _: FakeProvider(ProviderType.GOOGLE_DRIVE))
    assert not browsing.can_browse(google_account)
    with pytest.raises(BrowsingNotSupportedError):
        browsing.list_folders(google_account, None, lambda _: None)
