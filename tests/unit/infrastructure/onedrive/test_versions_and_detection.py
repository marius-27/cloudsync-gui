"""Detecting the OneDrive client and checking its version."""

import time
from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.processes import versions
from cloudsync_gui.infrastructure.providers.onedrive import (
    MINIMUM_SUPPORTED_VERSION,
    detect_onedrive_client,
    format_version,
    is_supported,
    parse_version,
    read_version_output,
)

ONEDRIVE = Path("/usr/bin/onedrive")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("onedrive v2.5.12", (2, 5, 12)),
        ("onedrive v2.5.12-1-g1a2b3c4", (2, 5, 12)),
        ("2.10.0", (2, 10, 0)),
        ("onedrive", None),
        ("v2.5", None),
    ],
)
def test_parse_version(text: str, expected: tuple[int, int, int] | None) -> None:
    assert parse_version(text) == expected


@pytest.mark.parametrize(
    ("version", "supported"),
    [
        ((2, 4, 25), False),
        (MINIMUM_SUPPORTED_VERSION, True),
        ((2, 5, 12), True),
        ((2, 10, 0), True),  # numeric, not text, comparison
        (None, False),
    ],
)
def test_is_supported(version: tuple[int, int, int] | None, supported: bool) -> None:
    assert is_supported(version) is supported


def test_format_version() -> None:
    assert format_version((2, 5, 0)) == "v2.5.0"


def test_missing_client() -> None:
    result = detect_onedrive_client(locate=lambda _name: None)
    assert result.executable is None
    assert not result.info.installed
    assert not result.info.usable


def test_supported_client() -> None:
    result = detect_onedrive_client(
        locate=lambda _name: ONEDRIVE, read_version=lambda _path: "onedrive v2.5.12"
    )
    assert result.executable == ONEDRIVE
    assert result.info.version == "v2.5.12"
    assert result.info.minimum_version == "v2.5.0"
    assert result.info.usable


@pytest.mark.parametrize("output", ["onedrive v2.4.25", "onedrive", None])
def test_old_or_unknown_version_is_unusable(output: str | None) -> None:
    result = detect_onedrive_client(
        locate=lambda _name: ONEDRIVE, read_version=lambda _path: output
    )
    assert result.info.installed
    assert not result.info.supported
    assert not result.info.usable


def is_running(pid: int) -> bool:
    """Whether ``pid`` exists and is not a zombie."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().split()[2] != "Z"
    except FileNotFoundError, ProcessLookupError:
        # The process ended, possibly while its /proc entry was being read.
        return False


def make_script(directory: Path, name: str, body: str) -> Path:
    script = directory / name
    script.write_text(f"#!/bin/sh\n{body}\n")
    script.chmod(0o755)
    return script


class TestReadVersionOutput:
    def test_returns_first_line(self, tmp_path: Path) -> None:
        script = make_script(tmp_path, "ok", "echo 'onedrive v2.5.12'; echo extra")
        assert read_version_output(script) == "onedrive v2.5.12"

    @pytest.mark.parametrize("body", ["exit 1", "true"])
    def test_failure_or_silence_gives_none(self, tmp_path: Path, body: str) -> None:
        assert read_version_output(make_script(tmp_path, "bad", body)) is None

    def test_missing_program_gives_none(self) -> None:
        assert read_version_output(Path("/nonexistent/onedrive")) is None

    def test_hanging_program_is_killed_with_its_children(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(versions, "VERSION_TIMEOUT_SECONDS", 0.3)
        marker = tmp_path / "child.pid"
        script = make_script(tmp_path, "hangs", f"sleep 30 & echo $! > {marker}; wait")

        started = time.monotonic()
        assert read_version_output(script) is None
        assert time.monotonic() - started < 3

        # The killed child may stay a zombie for a moment until the system
        # reaps it; a zombie no longer runs, so it counts as gone.
        child = int(marker.read_text())
        deadline = time.monotonic() + 2
        while is_running(child) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not is_running(child)
