"""The dependency report makes each engine's detection actionable."""

import pytest

from cloudsync_gui.dependency_check import describe, report
from cloudsync_gui.domain.models import EngineInfo


def test_reports_missing_and_available_engines(
    capsys: pytest.CaptureFixture[str],
) -> None:
    missing = EngineInfo(name="onedrive", installed=False)
    available = EngineInfo(name="rclone", installed=True, version="v1.76.0")

    assert report([("OneDrive", missing), ("Google Drive", available)]) == 1
    output = capsys.readouterr().out
    assert "OneDrive: onedrive not found on PATH." in output
    assert "Google Drive: rclone v1.76.0 OK." in output
    assert "Only the engine for the service you use is required." in output


def test_report_succeeds_when_both_engines_are_available(
    capsys: pytest.CaptureFixture[str],
) -> None:
    engine = EngineInfo(name="engine", installed=True, version="v2.5.0")
    assert report([("One", engine), ("Two", engine)]) == 0
    assert capsys.readouterr().out.count("OK.") == 2


def test_explains_unknown_old_and_incomplete_engines() -> None:
    unknown = EngineInfo(name="onedrive", installed=True, supported=False)
    old = EngineInfo(
        name="onedrive",
        installed=True,
        version="v2.4.0",
        supported=False,
        minimum_version="v2.5.0",
    )
    incomplete = EngineInfo(
        name="rclone",
        installed=True,
        version="v1.76.0",
        supported=False,
        unsupported_reason="This rclone build has no Google Drive backend.",
    )
    assert "version could not be determined" in describe("OneDrive", unknown)
    assert "v2.4.0" in describe("OneDrive", old)
    assert "v2.5.0 or newer" in describe("OneDrive", old)
    assert "no Google Drive backend" in describe("Google Drive", incomplete)
