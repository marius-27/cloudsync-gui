"""Private directories and files, whatever the umask and whatever was there."""

import os
import stat
from collections.abc import Iterator
from pathlib import Path

import pytest

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.infrastructure.locations import application_directories
from cloudsync_gui.infrastructure.permissions import (
    InsecureLocationError,
    enforce_private_tree,
    make_private_directory,
    write_private_file,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.providers.google_drive import (
    DriveSettings,
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    OneDriveConfig,
    OneDriveConfigStore,
)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.lstat().st_mode)


@pytest.fixture(autouse=True)
def permissive_umask() -> Iterator[None]:
    """The worst case: without the code's own care, everything is 0777/0666."""
    previous = os.umask(0)
    yield
    os.umask(previous)


# --- make_private_directory ---------------------------------------------------


def test_every_created_level_is_private(tmp_path: Path) -> None:
    target = tmp_path / "config" / "cloudsync-gui" / "rclone" / "acc"
    make_private_directory(target, private_from=tmp_path / "config" / "cloudsync-gui")
    for path in (target, target.parent, target.parent.parent, tmp_path / "config"):
        assert mode(path) == 0o700, path


def test_existing_levels_are_tightened_but_not_above(tmp_path: Path) -> None:
    base = tmp_path / "config"
    app = base / "cloudsync-gui"
    app.mkdir(parents=True)
    base.chmod(0o755)
    app.chmod(0o755)
    make_private_directory(app / "onedrive", private_from=app)
    assert mode(app) == 0o700
    assert mode(app / "onedrive") == 0o700
    assert mode(base) == 0o755  # e.g. ~/.config belongs to the user's setup


def test_symbolic_link_in_the_chain_is_refused(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o755)
    (tmp_path / "app").symlink_to(elsewhere)
    with pytest.raises(InsecureLocationError, match="symbolic link"):
        make_private_directory(tmp_path / "app" / "acc", private_from=tmp_path / "app")
    assert mode(elsewhere) == 0o755


def test_file_in_place_of_a_directory_is_refused(tmp_path: Path) -> None:
    (tmp_path / "app").write_text("x")
    with pytest.raises(OSError):
        make_private_directory(tmp_path / "app" / "acc", private_from=tmp_path / "app")


def test_path_outside_the_private_root_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        make_private_directory(tmp_path / "other", private_from=tmp_path / "app")


def test_making_private_twice_is_fine(tmp_path: Path) -> None:
    make_private_directory(tmp_path / "a" / "b", private_from=tmp_path / "a")
    make_private_directory(tmp_path / "a" / "b", private_from=tmp_path / "a")
    assert mode(tmp_path / "a" / "b") == 0o700


# --- write_private_file ---------------------------------------------------------


def test_file_is_private_even_when_replacing_a_loose_one(tmp_path: Path) -> None:
    target = tmp_path / "rclone.conf"
    target.write_text("old")
    target.chmod(0o644)
    write_private_file(target, "new ă")
    assert target.read_text(encoding="utf-8") == "new ă"
    assert mode(target) == 0o600
    assert sorted(p.name for p in tmp_path.iterdir()) == ["rclone.conf"]


def test_leftover_temporary_file_with_loose_mode_is_not_reused(tmp_path: Path) -> None:
    leftover = tmp_path / ".rclone.conf.tmp"
    leftover.write_text("stale")
    leftover.chmod(0o666)
    write_private_file(tmp_path / "rclone.conf", "fresh")
    assert mode(tmp_path / "rclone.conf") == 0o600
    assert not leftover.exists()


def test_temporary_symbolic_link_is_not_followed(tmp_path: Path) -> None:
    victim = tmp_path / "victim.txt"
    victim.write_text("precious")
    (tmp_path / ".rclone.conf.tmp").symlink_to(victim)
    write_private_file(tmp_path / "rclone.conf", "token")
    assert victim.read_text() == "precious"
    assert (tmp_path / "rclone.conf").read_text() == "token"


def test_failed_write_leaves_the_old_file(tmp_path: Path) -> None:
    target = tmp_path / "accounts.toml"
    write_private_file(target, "old")
    with pytest.raises(UnicodeEncodeError):
        write_private_file(target, "bad \udc80")
    assert target.read_text() == "old"
    assert not (tmp_path / ".accounts.toml.tmp").exists()


# --- enforce_private_tree -------------------------------------------------------


def test_tree_is_tightened_keeping_the_owners_bits(tmp_path: Path) -> None:
    root = tmp_path / "cloudsync-gui"
    (root / "rclone" / "acc").mkdir(parents=True, mode=0o755)
    root.chmod(0o755)
    (root / "rclone").chmod(0o755)
    loose = root / "rclone" / "acc" / "cache.db"
    loose.write_text("x")
    loose.chmod(0o664)
    script = root / "helper"
    script.write_text("x")
    script.chmod(0o755)
    private = root / "accounts.toml"
    private.write_text("x")
    private.chmod(0o600)

    tightened = enforce_private_tree(root)

    assert mode(root) == 0o700
    assert mode(root / "rclone" / "acc") == 0o700
    assert mode(loose) == 0o600
    assert mode(script) == 0o700
    assert mode(private) == 0o600
    assert private not in tightened
    assert loose in tightened
    assert enforce_private_tree(root) == []


def test_links_inside_are_neither_followed_nor_changed(tmp_path: Path) -> None:
    outside = tmp_path / "Documents"
    outside.mkdir(mode=0o755)
    (outside / "shared.txt").write_text("x")
    (outside / "shared.txt").chmod(0o644)
    root = tmp_path / "cloudsync-gui"
    root.mkdir(mode=0o700)
    (root / "link").symlink_to(outside)
    enforce_private_tree(root)
    assert mode(outside) == 0o755
    assert mode(outside / "shared.txt") == 0o644


def test_missing_tree_is_fine(tmp_path: Path) -> None:
    assert enforce_private_tree(tmp_path / "missing") == []


def test_root_that_is_a_link_is_refused(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "cloudsync-gui").symlink_to(tmp_path / "real")
    with pytest.raises(InsecureLocationError):
        enforce_private_tree(tmp_path / "cloudsync-gui")


def test_other_users_files_stop_everything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "cloudsync-gui"
    root.mkdir(mode=0o755)
    (root / "file").write_text("x")
    (root / "file").chmod(0o644)
    real_uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: real_uid + 1)
    with pytest.raises(InsecureLocationError, match="another user"):
        enforce_private_tree(root)
    monkeypatch.undo()
    assert mode(root) == 0o755
    assert mode(root / "file") == 0o644


# --- the stores -------------------------------------------------------------------


def test_stores_create_only_private_directories_and_files(tmp_path: Path) -> None:
    app = tmp_path / "config" / "cloudsync-gui"
    OneDriveConfigStore(app / "onedrive").write(
        AccountId("a"), OneDriveConfig(sync_dir=tmp_path / "OneDrive")
    )
    RcloneConfigStore(app / "rclone", tmp_path / "s", tmp_path / "c").write(
        AccountId("b"), DriveSettings()
    )
    TomlAccountRepository(app / "accounts.toml")._write({})
    for path in app.rglob("*"):
        expected = 0o700 if path.is_dir() else 0o600
        assert mode(path) == expected, path
    assert mode(app) == 0o700


def test_application_directories_follow_xdg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("CONFIG", "STATE", "CACHE"):
        monkeypatch.setenv(f"XDG_{name}_HOME", str(tmp_path / name.lower()))
    assert application_directories() == (
        tmp_path / "config" / "cloudsync-gui",
        tmp_path / "state" / "cloudsync-gui",
        tmp_path / "cache" / "cloudsync-gui",
    )
