"""Until the engines apply a selection (stage 13), they refuse to run one.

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
    SyncState,
)
from tests.unit.infrastructure.google_drive.test_provider import (
    Harness as GoogleHarness,
)
from tests.unit.infrastructure.onedrive.test_provider import (
    Harness as OneDriveHarness,
)

SELECTION = SelectiveSync.only(["Work"])


def selective(account: CloudAccount) -> CloudAccount:
    return replace(
        account, sync_target=replace(account.sync_target, selection=SELECTION)
    )


@pytest.mark.parametrize("command", ["sync_now", "start_sync"])
def test_onedrive_refuses(tmp_path: Path, command: str) -> None:
    harness = OneDriveHarness(tmp_path)
    harness.sign_in()
    account = selective(harness.account)
    getattr(harness.provider, command)(account)
    assert harness.runner.runs == []
    status = harness.provider.get_status(account)
    assert status.state is SyncState.ERROR
    assert "only some folders" in (status.error_message or "")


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
