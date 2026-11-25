"""Private data directories and folders that must never be synchronized."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import paths_overlap
from cloudsync_gui.infrastructure.locations import (
    private_data_roots,
    touches_private_data,
)


@pytest.mark.parametrize(
    ("first", "second", "expected"),
    [
        ("/home/a/Drive", "/home/a/Drive", True),
        ("/home/a/Drive/sub", "/home/a/Drive", True),
        ("/home/a", "/home/a/.config", True),
        ("/home/a/Drive", "/home/a/Drive 2", False),
        ("/home/a/Drive", "/home/a/Driv", False),
        ("/home/a/One", "/home/a/Two", False),
    ],
)
def test_paths_overlap(first: str, second: str, expected: bool) -> None:
    assert paths_overlap(Path(first), Path(second)) is expected
    assert paths_overlap(Path(second), Path(first)) is expected


def test_roots_follow_xdg_variables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("CONFIG", "STATE", "CACHE", "DATA"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    assert private_data_roots() == tuple(
        tmp_path / name for name in ("config", "state", "cache", "data")
    )


def test_roots_default_to_the_home_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CONFIG", "STATE", "CACHE", "DATA"):
        monkeypatch.setenv(f"XDG_{name}_HOME", "relative/ignored")
    home = Path.home()
    assert private_data_roots() == (
        home / ".config",
        home / ".local" / "state",
        home / ".cache",
        home / ".local" / "share",
    )


def test_home_folder_itself_is_refused() -> None:
    assert touches_private_data(Path.home(), private_data_roots())


def test_ordinary_folder_is_allowed(tmp_path: Path) -> None:
    assert not touches_private_data(tmp_path / "OneDrive", [tmp_path / ".config"])


def test_symbolic_link_to_private_data_is_caught(tmp_path: Path) -> None:
    private = tmp_path / ".config"
    private.mkdir()
    link = tmp_path / "Innocent"
    link.symlink_to(private)
    assert touches_private_data(link, [private])
