"""Compare real rclone filtering with the same model cases as OneDrive."""

import shutil
import subprocess
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import SelectiveSync
from cloudsync_gui.infrastructure.providers.google_drive.filters import rclone_filters
from tests.filtering_cases import FILES, SELECTIONS

RCLONE = shutil.which("rclone")
pytestmark = pytest.mark.skipif(RCLONE is None, reason="rclone not installed")


@pytest.mark.parametrize("selection", SELECTIONS, ids=str)
def test_rclone_synchronizes_what_was_chosen(
    tmp_path: Path, selection: SelectiveSync
) -> None:
    root = tmp_path / "files"
    root.mkdir()
    for name in FILES:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    command = [str(RCLONE), "lsf", str(root), "-R", "--files-only"]
    rules = rclone_filters(selection)
    if rules is not None:
        filters = tmp_path / "filters.txt"
        filters.write_text(rules, encoding="utf-8")
        command.extend(["--filter-from", str(filters)])
    result = subprocess.run(
        command, capture_output=True, text=True, check=True, timeout=30
    )

    assert set(result.stdout.splitlines()) == {
        name for name in FILES if selection.synchronizes(name)
    }
