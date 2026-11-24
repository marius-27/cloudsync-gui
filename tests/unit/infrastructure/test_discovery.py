"""Finding executables."""

import os
from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.processes import find_executable


def make_program(directory: Path, name: str, *, executable: bool = True) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    program = directory / name
    program.write_text("#!/bin/sh\n")
    program.chmod(0o755 if executable else 0o644)
    return program


def test_finds_program_in_path(tmp_path: Path) -> None:
    program = make_program(tmp_path / "bin", "rclone")
    found = find_executable(
        "rclone", search_path=str(tmp_path / "bin"), fallback_directories=()
    )
    assert found == program


def test_first_match_in_path_wins(tmp_path: Path) -> None:
    first = make_program(tmp_path / "a", "rclone")
    make_program(tmp_path / "b", "rclone")
    search_path = os.pathsep.join([str(tmp_path / "a"), str(tmp_path / "b")])

    assert find_executable("rclone", search_path=search_path) == first


def test_skips_files_that_are_not_executable(tmp_path: Path) -> None:
    make_program(tmp_path / "a", "rclone", executable=False)
    usable = make_program(tmp_path / "b", "rclone")
    search_path = os.pathsep.join([str(tmp_path / "a"), str(tmp_path / "b")])

    assert find_executable("rclone", search_path=search_path) == usable


def test_skips_directories(tmp_path: Path) -> None:
    (tmp_path / "rclone").mkdir()
    assert (
        find_executable("rclone", search_path=str(tmp_path), fallback_directories=())
        is None
    )


@pytest.mark.parametrize("relative_entry", ["", ".", "bin"])
def test_ignores_relative_path_entries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative_entry: str
) -> None:
    make_program(tmp_path, "onedrive")
    make_program(tmp_path / "bin", "onedrive")
    monkeypatch.chdir(tmp_path)

    found = find_executable(
        "onedrive", search_path=relative_entry, fallback_directories=()
    )
    assert found is None


def test_uses_fallback_directories_after_path(tmp_path: Path) -> None:
    program = make_program(tmp_path / "local-bin", "rclone")
    found = find_executable(
        "rclone", search_path="", fallback_directories=(tmp_path / "local-bin",)
    )
    assert found == program


def test_returns_none_when_missing(tmp_path: Path) -> None:
    assert (
        find_executable("rclone", search_path=str(tmp_path), fallback_directories=())
        is None
    )


@pytest.mark.parametrize("name", ["", ".", "..", "../rclone", "/usr/bin/rclone"])
def test_rejects_anything_but_a_bare_name(name: str) -> None:
    with pytest.raises(ValueError, match="bare program name"):
        find_executable(name)
