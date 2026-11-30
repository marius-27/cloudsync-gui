"""The OneDrive client synchronizes exactly the chosen folders (D26, D28).

Checked against an oracle transcribed from the client v2.5.12 source
(:mod:`tests.onedrive_client_filtering`), file by file.
"""

import pytest

from cloudsync_gui.domain.models import SelectiveSync
from cloudsync_gui.infrastructure.providers.onedrive.selection import (
    onedrive_rules,
)
from tests.onedrive_client_filtering import (
    dir_name_excluded,
    path_excluded,
    synchronizes,
)

FILES = (
    "notes.txt",
    "Work/report.txt",
    "Work/Old/draft.txt",
    "Work/Old/Deeper/x.txt",
    "Work/Older/y.txt",
    "Work/New/z.txt",
    "Workshop/w.txt",
    "Photos/a.jpg",
    "Photos/2023/b.jpg",
    "Photos/2024/c.jpg",
    "Photos/2024/Raw/d.raw",
    "Photos [2023]/e.jpg",
    "Photos 2023/f.jpg",
    "Music/Live/g.mp3",
    "Music/h.mp3",
    "Other/Work/Old/i.txt",
    "Other/Music/k.mp3",
    "Café/j.txt",
)

SELECTIONS = (
    SelectiveSync(),
    SelectiveSync.only(["Work"]),
    SelectiveSync.only(["Work"], ["Work/Old"]),
    SelectiveSync.only(["Work", "Photos/2024"], ["Work/Old", "Photos/2024/Raw"]),
    SelectiveSync.only(["Photos [2023]", "Café"]),
    SelectiveSync.only(["Work/Old"]),
    SelectiveSync.everything_except("Music"),
    SelectiveSync.everything_except("Work/Old", "Photos [2023]", "Music/Live"),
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
