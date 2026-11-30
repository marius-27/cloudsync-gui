"""The "browse cloud folders" use case."""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.application.errors import BrowsingNotSupportedError
from cloudsync_gui.application.selection import FolderBrowsing
from cloudsync_gui.domain.contracts import (
    BrowsingProvider,
    CancelListing,
    FolderListCallback,
)
from cloudsync_gui.domain.models import (
    CloudAccount,
    FolderListing,
    FolderListingFailure,
    ProviderType,
)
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


class DeferredProvider(FakeProvider, BrowsingProvider):
    """Answers later, like rclone."""

    def __init__(self, answer: FolderListing | FolderListingFailure) -> None:
        super().__init__(ProviderType.GOOGLE_DRIVE)
        self.answer = answer
        self.pending: list[FolderListCallback] = []
        self.cancelled = 0

    def list_folders(
        self,
        account: CloudAccount,
        folder: PurePosixPath | None,
        on_done: FolderListCallback,
    ) -> CancelListing:
        self.pending.append(on_done)

        def cancel() -> None:
            self.cancelled += 1

        return cancel

    def reply(self) -> None:
        self.pending.pop()(self.answer)


def local(root: Path, folder: PurePosixPath | None) -> FolderListing:
    assert root == Path("/home/user/OneDrive")
    return FolderListing(folder, ("Drafts", "Work"))


def both(
    provider: FakeProvider, account: CloudAccount
) -> tuple[list[object], CancelListing]:
    results: list[object] = []
    cancel = FolderBrowsing(lambda _: provider, local).list_both(
        account, None, results.append
    )
    return results, cancel


def test_both_sides_together(google_account: CloudAccount) -> None:
    provider = DeferredProvider(FolderListing(None, ("Shared", "Work")))
    results, _ = both(provider, google_account)
    assert results == []  # waits for the cloud
    provider.reply()
    assert results == [
        FolderListing(
            None,
            ("Drafts", "Shared", "Work"),
            only_here=frozenset({"Drafts"}),
            only_online=frozenset({"Shared"}),
        )
    ]


def test_the_cloud_failing_still_shows_this_computer(
    google_account: CloudAccount,
) -> None:
    provider = DeferredProvider(FolderListingFailure("Known after the first sync."))
    results, _ = both(provider, google_account)
    provider.reply()
    assert results == [
        FolderListing(None, ("Drafts", "Work"), notice="Known after the first sync.")
    ]


def test_cancelling_reaches_the_cloud(google_account: CloudAccount) -> None:
    provider = DeferredProvider(FolderListing(None, ()))
    _, cancel = both(provider, google_account)
    cancel()
    assert provider.cancelled == 1


def test_engines_that_cannot_list_show_this_computer(
    google_account: CloudAccount,
) -> None:
    results, _ = both(FakeProvider(ProviderType.GOOGLE_DRIVE), google_account)
    (result,) = results
    assert isinstance(result, FolderListing)
    assert result.names == ("Drafts", "Work")
    assert result.notice == "Only the folders on this computer can be shown."
