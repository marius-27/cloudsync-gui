"""Listing the folders of an account, to choose which ones to synchronize."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import PurePosixPath


def _sorted(names: Iterable[str]) -> tuple[str, ...]:
    """Without duplicates, sorted as people read them (ignoring case)."""
    return tuple(sorted(set(names), key=lambda n: (n.casefold(), n)))


@dataclass(frozen=True, slots=True)
class FolderListing:
    """The folders directly inside ``folder`` (None: the synchronized root)."""

    folder: PurePosixPath | None
    names: tuple[str, ...]
    """Folder names, sorted as people read them (ignoring case)."""
    only_here: frozenset[str] = field(default_factory=frozenset)
    """Folders found on this computer but not in the cloud."""
    only_online: frozenset[str] = field(default_factory=frozenset)
    """Folders found in the cloud but not on this computer."""
    notice: str | None = None
    """Why one side could not be listed, when the other one was."""

    def __post_init__(self) -> None:
        object.__setattr__(self, "names", _sorted(self.names))


@dataclass(frozen=True, slots=True)
class FolderListingFailure:
    """Why the folders could not be listed."""

    message: str
    sign_in_required: bool = False


def merge_listings(
    here: FolderListing | FolderListingFailure,
    online: FolderListing | FolderListingFailure,
) -> FolderListing | FolderListingFailure:
    """Both sides' folders together: a selection applies to both.

    If only one side could be listed, its folders are shown with the other
    side's reason as a notice. If neither could, the cloud's reason is
    given (it is the one that may need a sign-in).
    """
    if isinstance(here, FolderListingFailure) and isinstance(
        online, FolderListingFailure
    ):
        return online
    if isinstance(online, FolderListingFailure):
        assert isinstance(here, FolderListing)
        return FolderListing(here.folder, here.names, notice=online.message)
    if isinstance(here, FolderListingFailure):
        return FolderListing(online.folder, online.names, notice=here.message)
    local, cloud = set(here.names), set(online.names)
    return FolderListing(
        online.folder,
        tuple(local | cloud),
        only_here=frozenset(local - cloud),
        only_online=frozenset(cloud - local),
    )
