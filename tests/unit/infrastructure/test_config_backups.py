"""Backups of the settings and synchronization state (D22)."""

import json
import stat
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.application.errors import ConfigurationBackupError
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    Secret,
    SyncTarget,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.persistence.config_backups import (
    MANIFEST_NAME,
    ConfigBackupStore,
)
from cloudsync_gui.infrastructure.persistence.folder_history import (
    JsonFolderHistory,
)
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    mark_reconciled,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    DriveSettings,
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.google_drive.encryption import (
    encrypt_config,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    OneDriveConfig,
    OneDriveConfigStore,
)
from tests.fakes import InMemoryCredentialStore

START = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
ENCRYPTED = encrypt_config("[gdrive]\ntype = drive\n", Secret("password"))


class Clock:
    """Each call is one second later, so backups get distinct times."""

    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return tmp_path / "config" / "cloudsync-gui"


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state" / "cloudsync-gui"


@pytest.fixture
def make_store(config: Path, state: Path) -> Callable[..., ConfigBackupStore]:
    def make(keep: int = 10) -> ConfigBackupStore:
        return ConfigBackupStore(config, state, keep=keep, now=Clock())

    return make


@pytest.fixture
def store(make_store: Callable[..., ConfigBackupStore]) -> ConfigBackupStore:
    return make_store()


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def full_settings(config: Path, state: Path) -> None:
    """What the application keeps for one OneDrive and one Google account."""
    write(config / "accounts.toml", "version = 1\n")
    onedrive = config / "onedrive" / "od1"
    write(onedrive / "config", 'sync_dir = "/home/u/OneDrive"\n')
    write(onedrive / "cloudsync-two-way-ready", "/home/u/OneDrive")
    write(onedrive / "refresh_token", "ONEDRIVE-SECRET")
    write(onedrive / ".refresh_token.previous", "OLD-SECRET")
    write(onedrive / "items.sqlite3", "database")
    write(onedrive / ".sign-in" / "response-url", "https://login?code=SECRET")
    write(onedrive / ".cloudsync.lock", "")
    write(config / "rclone" / "gd1" / "rclone.conf", ENCRYPTED)
    workdir = state / "rclone" / "gd1" / "bisync"
    write(workdir / "home_u_Drive..gdrive_.path1.lst", "listing 1\n")
    write(workdir / "home_u_Drive..gdrive_.path2.lst", "listing 2\n")
    write(workdir / "cloudsync-reconciled.json", '{"local": "/home/u/Drive"}\n')
    write(workdir / "home_u_Drive..gdrive_.lck", '{"PID": 1}')
    write(workdir / ".cloudsync-reconciled.json.tmp", "half written")
    write(state / "folders-with-files.json", '["od1"]\n')
    write(state / "conflicts" / "gd1.json", '{"version": 1, "conflicts": []}\n')
    write(state / "conflicts" / "gd1.json.unreadable-20261201-090000", "x")
    write(state / "logs" / "cloudsync-gui.log", "log")


def files_in(directory: Path) -> set[str]:
    return {
        str(path.relative_to(directory))
        for path in directory.rglob("*")
        if path.is_file() and path.name != MANIFEST_NAME
    }


def test_settings_and_state_are_saved_but_never_tokens(
    store: ConfigBackupStore, config: Path, state: Path
) -> None:
    full_settings(config, state)
    backup = store.back_up("before a test")

    assert backup is not None
    assert files_in(backup) == {
        "config/accounts.toml",
        "config/onedrive/od1/config",
        "config/onedrive/od1/cloudsync-two-way-ready",
        "config/rclone/gd1/rclone.conf",
        "state/rclone/gd1/bisync/home_u_Drive..gdrive_.path1.lst",
        "state/rclone/gd1/bisync/home_u_Drive..gdrive_.path2.lst",
        "state/rclone/gd1/bisync/cloudsync-reconciled.json",
        "state/folders-with-files.json",
        "state/conflicts/gd1.json",
    }
    every_byte = b"".join(p.read_bytes() for p in backup.rglob("*") if p.is_file())
    assert b"SECRET" not in every_byte


def test_a_plain_rclone_configuration_holds_a_token_and_is_left_out(
    store: ConfigBackupStore, config: Path
) -> None:
    write(config / "accounts.toml", "version = 1\n")
    write(config / "rclone" / "gd1" / "rclone.conf", "[gdrive]\ntoken = {SECRET}\n")
    backup = store.back_up("test")
    assert backup is not None
    assert files_in(backup) == {"config/accounts.toml"}


def test_backups_are_private_and_record_why_and_when(
    store: ConfigBackupStore, config: Path, state: Path
) -> None:
    full_settings(config, state)
    backup = store.back_up("before removing account 'Work'")
    assert backup is not None
    assert backup.parent == state / "config-backups"
    for path in [backup.parent, *backup.rglob("*")]:
        mode = stat.S_IMODE(path.stat().st_mode)
        assert mode == (0o700 if path.is_dir() else 0o600), path

    (listed,) = store.backups()
    assert listed.path == backup
    assert listed.reason == "before removing account 'Work'"
    assert listed.created_at == START + timedelta(seconds=1)


def test_nothing_is_written_before_there_are_settings(
    store: ConfigBackupStore, state: Path
) -> None:
    assert store.back_up("first account") is None
    assert not (state / "config-backups").exists()


def test_unchanged_settings_reuse_the_newest_backup(
    store: ConfigBackupStore, config: Path
) -> None:
    accounts = write(config / "accounts.toml", "version = 1\n")
    first = store.back_up("one")
    assert store.back_up("two") == first
    accounts.write_text("version = 1\n# changed\n")
    second = store.back_up("three")
    assert second not in (None, first)
    assert [b.reason for b in store.backups()] == ["three", "one"]


def test_only_the_newest_backups_are_kept(
    make_store: Callable[..., ConfigBackupStore], config: Path
) -> None:
    store = make_store(keep=3)
    accounts = config / "accounts.toml"
    for number in range(5):
        write(accounts, f"# {number}\n")
        store.back_up(f"change {number}")
    assert [b.reason for b in store.backups()] == ["change 4", "change 3", "change 2"]
    assert len(list(store.root.iterdir())) == 3


def test_a_partial_backup_left_by_a_crash_is_never_listed_and_is_cleaned_up(
    store: ConfigBackupStore, config: Path
) -> None:
    write(config / "accounts.toml", "version = 1\n")
    crashed = store.root / "2026-11-29_10-00-00_000000.partial"
    write(crashed / "config" / "accounts.toml", "old")
    assert store.backups() == []
    store.back_up("test")
    assert not crashed.exists()


def test_damaged_backups_are_ignored(store: ConfigBackupStore, config: Path) -> None:
    write(config / "accounts.toml", "version = 1\n")
    backup = store.back_up("test")
    assert backup is not None
    (backup / MANIFEST_NAME).write_text("{not json")
    assert store.backups() == []


def test_symbolic_links_are_never_followed(
    store: ConfigBackupStore, config: Path, state: Path, tmp_path: Path
) -> None:
    secret = write(tmp_path / "elsewhere" / "id_rsa", "PRIVATE KEY")
    config.mkdir(parents=True)
    (config / "accounts.toml").symlink_to(secret)
    write(config / "onedrive" / "real" / "config", "x")
    (config / "onedrive" / "linked").symlink_to(secret.parent)
    workdir = state / "rclone" / "gd1" / "bisync"
    write(workdir / "a.path1.lst", "listing")
    (workdir / "b.path1.lst").symlink_to(secret)

    backup = store.back_up("test")
    assert backup is not None
    assert files_in(backup) == {
        "config/onedrive/real/config",
        "state/rclone/gd1/bisync/a.path1.lst",
    }


def test_a_backup_that_cannot_be_written_is_an_error_and_leaves_nothing(
    store: ConfigBackupStore, config: Path, state: Path
) -> None:
    write(config / "accounts.toml", "version = 1\n")
    write(state / "config-backups", "a file where the folder should be")
    with pytest.raises(ConfigurationBackupError, match="could not be backed up"):
        store.back_up("test")
    assert (state / "config-backups").is_file()


def test_restoring_puts_the_settings_back_and_keeps_the_current_ones(
    store: ConfigBackupStore, config: Path, state: Path
) -> None:
    full_settings(config, state)
    old = store.back_up("before a change")
    assert old is not None

    write(config / "accounts.toml", "version = 1\n# newer\n")
    (config / "onedrive" / "od1" / "cloudsync-two-way-ready").unlink()
    write(config / "onedrive" / "od1" / "refresh_token", "NEW-TOKEN")
    workdir = state / "rclone" / "gd1" / "bisync"
    write(workdir / "home_u_Drive..gdrive_.path1.lst", "newer listing\n")
    write(workdir / "home_u_Drive..gdrive_.path1.lst-new", "left by a run\n")

    (backup,) = [b for b in store.backups() if b.path == old]
    safety = store.restore(backup)

    assert (config / "accounts.toml").read_text() == "version = 1\n"
    marker = config / "onedrive" / "od1" / "cloudsync-two-way-ready"
    assert marker.read_text() == "/home/u/OneDrive"
    assert stat.S_IMODE(marker.stat().st_mode) == 0o600
    assert (workdir / "home_u_Drive..gdrive_.path1.lst").read_text() == "listing 1\n"
    # Listings from another moment would describe the wrong files.
    assert not (workdir / "home_u_Drive..gdrive_.path1.lst-new").exists()
    # Tokens are not in backups and stay as they are.
    assert (config / "onedrive" / "od1" / "refresh_token").read_text() == "NEW-TOKEN"
    assert (config / "onedrive" / "od1" / "items.sqlite3").exists()

    assert safety is not None and safety != old
    assert (safety / "config" / "accounts.toml").read_text() == (
        "version = 1\n# newer\n"
    )
    assert store.backups()[0].reason == f"before restoring the backup {old.name}"


def test_a_damaged_backup_is_not_restored_at_all(
    store: ConfigBackupStore, config: Path, state: Path
) -> None:
    full_settings(config, state)
    old = store.back_up("test")
    assert old is not None
    write(config / "accounts.toml", "current\n")
    (old / "state" / "folders-with-files.json").write_text("tampered")

    with pytest.raises(ConfigurationBackupError, match="damaged"):
        store.restore(store.backups()[0])
    assert (config / "accounts.toml").read_text() == "current\n"


@pytest.mark.parametrize(
    "key",
    [
        "config/../../outside",
        "../outside",
        "elsewhere/file",
        "state/config-backups/x",
        "config",
    ],
)
def test_a_backup_cannot_write_outside_the_settings(
    store: ConfigBackupStore, config: Path, key: str
) -> None:
    write(config / "accounts.toml", "version = 1\n")
    backup = store.back_up("test")
    assert backup is not None
    manifest = json.loads((backup / MANIFEST_NAME).read_text())
    manifest["files"][key] = "0" * 64
    (backup / MANIFEST_NAME).write_text(json.dumps(manifest))

    with pytest.raises(ConfigurationBackupError, match="Unexpected file"):
        store.restore(store.backups()[0])


def test_the_files_the_real_stores_write_are_the_ones_backed_up(
    config: Path, state: Path, tmp_path: Path
) -> None:
    """Guards against a store moving its files where backups do not look."""
    folder = tmp_path / "Drive"
    account = CloudAccount(
        id=AccountId("gd1"),
        display_name="Work",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
    )
    TomlAccountRepository(config / "accounts.toml").save(
        AccountProfile(account=account, created_at=START)
    )
    onedrive = OneDriveConfigStore(config / "onedrive")
    onedrive.write(AccountId("od1"), OneDriveConfig(sync_dir=folder))
    onedrive.mark_two_way_ready(AccountId("od1"), folder)
    rclone = RcloneConfigStore(
        config / "rclone",
        state / "rclone",
        tmp_path / "cache",
        credentials=InMemoryCredentialStore(),
    )
    rclone.write(AccountId("gd1"), DriveSettings())
    workdir = rclone.prepare_workdir(AccountId("gd1"))
    mark_reconciled(workdir, folder, "gdrive:/", "fingerprint", START)
    JsonFolderHistory(state / "folders-with-files.json").remember(
        AccountId("gd1"), has_files=True
    )

    backup = ConfigBackupStore(config, state, now=Clock()).back_up("test")
    assert backup is not None
    assert files_in(backup) == {
        "config/accounts.toml",
        "config/onedrive/od1/config",
        "config/onedrive/od1/cloudsync-two-way-ready",
        "config/rclone/gd1/rclone.conf",
        "state/rclone/gd1/bisync/cloudsync-reconciled.json",
        "state/folders-with-files.json",
    }
