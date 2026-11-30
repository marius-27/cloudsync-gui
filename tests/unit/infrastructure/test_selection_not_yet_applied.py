"""Until rclone applies a selection (stage 13, commit 5), it refuses to run one.

Running anyway would synchronize every folder, not the ones chosen.
"""

from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import (
    CloudAccount,
    PreviewFailure,
    SelectiveSync,
    SyncDirection,
    SyncPreview,
)
from tests.unit.infrastructure.google_drive.test_provider import (
    Harness as GoogleHarness,
)

SELECTION = SelectiveSync.only(["Work"])


def selective(account: CloudAccount) -> CloudAccount:
    return replace(
        account, sync_target=replace(account.sync_target, selection=SELECTION)
    )


@pytest.mark.parametrize("direction", list(SyncDirection))
def test_google_drive_refuses(tmp_path: Path, direction: SyncDirection) -> None:
    harness = GoogleHarness(tmp_path)
    account = harness.account(direction)
    harness.sign_in(account)
    (harness.root / "GoogleDrive").mkdir()
    account = selective(account)
    harness.provider.sync_now(account)
    assert harness.runner.runs == []
    assert "only some folders" in (
        harness.provider.get_status(account).error_message or ""
    )


def test_previews_are_refused_too(tmp_path: Path) -> None:
    harness = GoogleHarness(tmp_path)
    account = harness.account(SyncDirection.DOWNLOAD_ONLY)
    harness.sign_in(account)
    results: list[SyncPreview | PreviewFailure] = []
    harness.provider.preview(selective(account), results.append)
    assert harness.runner.runs == []
    (result,) = results
    assert isinstance(result, PreviewFailure)
    assert "only some folders" in result.message
