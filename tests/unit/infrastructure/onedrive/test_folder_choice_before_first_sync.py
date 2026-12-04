"""OneDrive before its first synchronization: folders come from this computer."""

from pathlib import Path

from cloudsync_gui.application.selection import FolderBrowsing
from cloudsync_gui.domain.models import FolderListing, FolderListingFailure
from cloudsync_gui.infrastructure.local_folders import list_local_folders
from cloudsync_gui.infrastructure.providers.onedrive.remote_folders import (
    NOT_SYNCHRONIZED_YET,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness


def test_the_local_folders_are_shown_with_the_reason(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in(first_two_way_done=False)
    local = harness.account.sync_target.local_path
    for folder in ("Documents", "Pictures"):
        (local / folder).mkdir(parents=True)
    browsing = FolderBrowsing(lambda _: harness.provider, list_local_folders)
    results: list[FolderListing | FolderListingFailure] = []
    browsing.list_both(harness.account, None, results.append)
    assert results == [
        FolderListing(None, ("Documents", "Pictures"), notice=NOT_SYNCHRONIZED_YET)
    ]
    assert harness.runner.runs == []  # the client is never started for this
