"""Listing the folders of an account, to choose which ones to synchronize."""

from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True, slots=True)
class FolderListing:
    """The folders directly inside ``folder`` (None: the synchronized root)."""

    folder: PurePosixPath | None
    names: tuple[str, ...]
    """Folder names, sorted as the user reads them (ignoring case)."""

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "names",
            tuple(sorted(set(self.names), key=lambda n: (n.casefold(), n))),
        )


@dataclass(frozen=True, slots=True)
class FolderListingFailure:
    """Why the folders could not be listed."""

    message: str
    sign_in_required: bool = False
