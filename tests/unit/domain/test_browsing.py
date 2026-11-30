"""Folder listings, and both sides' folders together."""

from pathlib import PurePosixPath

from cloudsync_gui.domain.models import (
    FolderListing,
    FolderListingFailure,
    merge_listings,
)

P = PurePosixPath


def test_names_are_sorted_as_people_read_them() -> None:
    listing = FolderListing(None, ("b", "B", "a", "Ä", "b"))
    assert listing.names == ("a", "B", "b", "Ä")


def test_both_sides_together_say_where_a_folder_is_missing() -> None:
    here = FolderListing(P("Work"), ("Drafts", "Reports"))
    online = FolderListing(P("Work"), ("Reports", "Shared"))
    assert merge_listings(here, online) == FolderListing(
        P("Work"),
        ("Drafts", "Reports", "Shared"),
        only_here=frozenset({"Drafts"}),
        only_online=frozenset({"Shared"}),
    )


def test_one_side_missing_gives_the_other_with_a_notice() -> None:
    here = FolderListing(None, ("Work",))
    online = FolderListing(None, ("Photos",))
    cloud_down = FolderListingFailure("OneDrive's folders are known later.")
    disk_gone = FolderListingFailure("The folder is not available.")
    assert merge_listings(here, cloud_down) == FolderListing(
        None, ("Work",), notice="OneDrive's folders are known later."
    )
    assert merge_listings(disk_gone, online) == FolderListing(
        None, ("Photos",), notice="The folder is not available."
    )


def test_both_missing_gives_the_clouds_reason() -> None:
    online = FolderListingFailure("Sign in again.", sign_in_required=True)
    assert merge_listings(FolderListingFailure("gone"), online) is online
