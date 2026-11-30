"""The OneDrive client synchronizes exactly the chosen folders (D26, D28).

Checked against an oracle transcribed from the client v2.5.12 source
(:mod:`tests.onedrive_client_filtering`), file by file.
"""

import pytest

from cloudsync_gui.domain.models import SelectiveSync
from cloudsync_gui.infrastructure.providers.onedrive.selection import (
    onedrive_rules,
)
from tests.filtering_cases import FILES, SELECTIONS
from tests.onedrive_client_filtering import (
    dir_name_excluded,
    path_excluded,
    synchronizes,
)


@pytest.mark.parametrize("selection", SELECTIONS, ids=str)
def test_the_client_synchronizes_what_was_chosen(selection: SelectiveSync) -> None:
    rules = onedrive_rules(selection)
    skip_dir = "|".join(rules.skip_dir)
    differences = {
        file: synchronizes(file, rules.sync_list, skip_dir)
        for file in FILES
        if synchronizes(file, rules.sync_list, skip_dir) != selection.synchronizes(file)
    }
    assert differences == {}


def test_exclusions_in_sync_list_would_exclude_their_parent() -> None:
    """Why exclusions go to skip_dir: an exact "!/Work/Old" in sync_list also
    matches "/Work" by its first segment, and the client excludes it."""
    old_rules = ["!/Work/Old", "/Work"]
    assert path_excluded("Work", old_rules)
    assert not synchronizes("Work/report.txt", "!/Work/Old\n/Work\n", "")


def test_skip_dir_paths_are_anchored_at_the_root() -> None:
    assert dir_name_excluded("Work/Old", "/Work/Old")
    assert not dir_name_excluded("Other/Work/Old", "/Work/Old")
    assert not dir_name_excluded("Work/Older", "/Work/Old")
    assert not dir_name_excluded("Work", "/Work/Old")
    assert dir_name_excluded("Photos [2023]", "/Photos [2023]")
    assert not dir_name_excluded("Photos 2", "/Photos [2023]")


def test_where_the_client_differs_skip_dir_ignores_case() -> None:
    """OneDrive itself ignores case, so "music" and "Music" are one folder
    online; locally, a second folder differing only in case is left out too."""
    assert dir_name_excluded("music", "/Music")
    # The model compares names exactly; the client is stricter here.
    assert SelectiveSync.everything_except("Music").synchronizes("music/x.mp3")
