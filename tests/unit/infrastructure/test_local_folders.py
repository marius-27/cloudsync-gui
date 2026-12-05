"""Folders on this computer, one level at a time."""

import os
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import FolderListing, FolderListingFailure
from cloudsync_gui.infrastructure.local_folders import list_local_folders

P = PurePosixPath


@pytest.fixture
def root(tmp_path: Path) -> Path:
    root = tmp_path / "Drive"
    for folder in ("Work/2026", "Work/Old", "Photos [2023]", ".hidden", "Café"):
        (root / folder).mkdir(parents=True)
    (root / "notes.txt").write_text("a file")
    (root / ".cloudsync-check").write_text("check")
    outside = tmp_path / "outside"
    (outside / "secret").mkdir(parents=True)
    (root / "Linked").symlink_to(outside)
    (root / "Work" / "Out").symlink_to(outside)
    return root


def test_real_folders_only(root: Path) -> None:
    assert list_local_folders(root, None) == FolderListing(
        None, (".hidden", "Café", "Photos [2023]", "Work")
    )
    assert list_local_folders(root, P("Work")) == FolderListing(
        P("Work"), ("2026", "Old")
    )
    assert list_local_folders(root, P("Work/2026")) == FolderListing(P("Work/2026"), ())


@pytest.mark.parametrize("folder", ["Linked", "Work/Out", "notes.txt", "Missing"])
def test_links_files_and_missing_folders_are_never_opened(
    root: Path, folder: str
) -> None:
    result = list_local_folders(root, P(folder))
    assert result == FolderListingFailure(
        f"The folder {folder} is not on this computer."
    )


def test_the_local_folder_itself_missing(tmp_path: Path) -> None:
    result = list_local_folders(tmp_path / "Unplugged", None)
    assert isinstance(result, FolderListingFailure)
    assert "not available" in result.message


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_an_unreadable_folder_is_explained(root: Path) -> None:
    locked = root / "Work"
    locked.chmod(0o000)
    try:
        result = list_local_folders(root, P("Work"))
    finally:
        locked.chmod(0o755)
    assert isinstance(result, FolderListingFailure)
    assert "could not be read" in result.message
