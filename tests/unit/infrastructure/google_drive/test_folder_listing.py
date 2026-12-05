"""Listing Google Drive folders with ``rclone lsjson`` (D27), fake runner."""

import json
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    EngineInfo,
    FolderListing,
    FolderListingFailure,
    SelectiveSync,
    SyncDirection,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RcloneDetection,
)
from cloudsync_gui.infrastructure.providers.google_drive.storage import (
    parse_folder_list_json,
)
from tests.unit.infrastructure.google_drive.test_provider import Harness

MISSING = RcloneDetection(
    info=EngineInfo(name="rclone", installed=False), executable=None
)

OK = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
LSJSON = json.dumps(
    [
        {"Path": "Work", "Name": "Work", "Size": -1, "IsDir": True},
        {"Path": "archive", "Name": "archive", "Size": -1, "IsDir": True},
        {"Path": "a.txt", "Name": "a.txt", "Size": 3, "IsDir": False},
    ],
    indent=1,
)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def listed(
    harness: Harness, folder: str | None = None, remote: str = "/"
) -> list[FolderListing | FolderListingFailure]:
    account = harness.account()
    account = replace(
        account,
        sync_target=replace(account.sync_target, remote_path=PurePosixPath(remote)),
    )
    harness.sign_in(account)
    results: list[FolderListing | FolderListingFailure] = []
    harness.provider.list_folders(
        account, None if folder is None else PurePosixPath(folder), results.append
    )
    return results


def answer(harness: Harness, text: str, result: ProcessResult = OK) -> None:
    run = harness.runner.last
    for line in text.splitlines():
        run.emit(line, OutputStream.STDOUT)
    run.finish(result)


def test_one_level_of_folders_inside_the_synchronized_folder(
    harness: Harness,
) -> None:
    results = listed(harness, "Projects/2026", remote="/Shared")
    arguments = harness.runner.last.spec.arguments
    assert arguments[arguments.index("lsjson") + 1] == "gdrive:/Shared/Projects/2026"
    assert "--dirs-only" in arguments
    assert arguments[arguments.index("--max-depth") + 1] == "1"
    answer(harness, LSJSON)
    assert results == [
        FolderListing(PurePosixPath("Projects/2026"), ("archive", "Work"))
    ]


def test_the_root_of_the_drive(harness: Harness) -> None:
    results = listed(harness)
    assert harness.runner.last.spec.arguments[-6] == "gdrive:/"
    answer(harness, "[]")
    assert results == [FolderListing(None, ())]


def test_it_lists_whatever_the_selection_or_direction(harness: Harness) -> None:
    account = harness.account(SyncDirection.DOWNLOAD_ONLY)
    account = replace(
        account,
        sync_target=replace(
            account.sync_target, selection=SelectiveSync.only(["Work"])
        ),
    )
    harness.sign_in(account)
    harness.provider.list_folders(account, None, lambda _: None)
    assert "lsjson" in harness.runner.last.spec.arguments
    # Listing is not a run: the account's status is untouched.
    assert harness.changes == []


def test_an_expired_sign_in_is_reported(harness: Harness) -> None:
    results = listed(harness)
    harness.runner.last.finish(
        ProcessResult(
            exit_status=ExitStatus.NORMAL,
            exit_code=1,
            error_output=("Failed to create file system: ... invalid_grant",),
        )
    )
    (result,) = results
    assert isinstance(result, FolderListingFailure)
    assert result.sign_in_required


def test_other_failures_are_explained(harness: Harness) -> None:
    results = listed(harness, "Gone")
    harness.runner.last.finish(
        ProcessResult(
            exit_status=ExitStatus.NORMAL,
            exit_code=3,
            error_output=("ERROR : directory not found",),
        )
    )
    assert results == [
        FolderListingFailure(
            "The Google Drive folders could not be listed. ERROR : directory not found"
        )
    ]


def test_cancelling_reports_nothing(harness: Harness) -> None:
    account = harness.account()
    harness.sign_in(account)
    results: list[object] = []
    cancel = harness.provider.list_folders(account, None, results.append)
    cancel()
    assert harness.runner.last.handle.stop_requests
    harness.runner.last.finish(OK)
    assert results == []


def test_not_signed_in_starts_nothing(harness: Harness) -> None:
    results: list[object] = []
    harness.provider.list_folders(harness.account(), None, results.append)
    assert harness.runner.runs == []
    (result,) = results
    assert isinstance(result, FolderListingFailure) and result.sign_in_required


def test_without_rclone(tmp_path: Path) -> None:
    harness = Harness(tmp_path, MISSING)
    results: list[object] = []
    harness.provider.list_folders(harness.account(), None, results.append)
    assert harness.runner.runs == []
    assert results == [FolderListingFailure("rclone is missing or unsupported.")]


@pytest.mark.parametrize(
    "text", ["not json", "{}", '[{"IsDir": true}]', '[{"Name": 5}]', "[3]"]
)
def test_unexpected_output_is_refused(text: str) -> None:
    with pytest.raises(ValueError):
        parse_folder_list_json(text)
