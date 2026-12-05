"""The selection as the OneDrive client's rules (D28), and their files."""

import sqlite3
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SelectiveSync,
    SyncTarget,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    DATABASE_FILE_NAME,
    SYNC_LIST_FILE_NAME,
    ConfigWriteResult,
    OneDriveConfig,
    OneDriveConfigStore,
    parse_config,
)
from cloudsync_gui.infrastructure.providers.onedrive.selection import (
    EVERYTHING,
    SYNC_LIST_HEADER,
    onedrive_rules,
)

ID = AccountId("personal")


def test_only_some_folders_includes_in_sync_list_and_excludes_in_skip_dir() -> None:
    """Never "!/A/Old" in sync_list: the client 2.5.12 then excludes /A too."""
    rules = onedrive_rules(
        SelectiveSync.only(["Photos [2023]/Best", "Documents"], ["Documents/Old Stuff"])
    )
    assert rules.sync_list == SYNC_LIST_HEADER + "/Documents\n/Photos [2023]/Best\n"
    assert rules.skip_dir == ("/Documents/Old Stuff",)


def test_everything_except_is_skip_dir() -> None:
    rules = onedrive_rules(SelectiveSync.everything_except("Videos", "Music/Live"))
    assert rules == type(rules)(None, ("/Music/Live", "/Videos"))


def test_everything_has_no_rules() -> None:
    assert onedrive_rules(SelectiveSync()) == EVERYTHING


@pytest.mark.parametrize("name", ["a|b", "a*b", "what?", 'say "hi"', " padded "])
def test_names_onedrive_does_not_allow_are_refused(name: str) -> None:
    with pytest.raises(ValueError, match="OneDrive does not allow"):
        onedrive_rules(SelectiveSync.only([name]))


def test_signatures_tell_rules_apart() -> None:
    signatures = {
        onedrive_rules(selection).signature
        for selection in (
            SelectiveSync(),
            SelectiveSync.only(["A"]),
            SelectiveSync.only(["A", "B"]),
            SelectiveSync.everything_except("A"),
        )
    }
    assert len(signatures) == 4


def account(tmp_path: Path, selection: SelectiveSync) -> CloudAccount:
    return CloudAccount(
        id=ID,
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(
            local_path=tmp_path / "OneDrive",
            remote_path=PurePosixPath("/"),
            selection=selection,
        ),
    )


def write(
    store: OneDriveConfigStore, tmp_path: Path, selection: SelectiveSync
) -> ConfigWriteResult:
    return store.write(ID, OneDriveConfig.for_account(account(tmp_path, selection)))


@pytest.fixture
def store(tmp_path: Path) -> OneDriveConfigStore:
    return OneDriveConfigStore(tmp_path / "config")


def synced(store: OneDriveConfigStore) -> None:
    """As after the client's first run: it has a database."""
    sqlite3.connect(store.config_dir(ID) / DATABASE_FILE_NAME).close()


def test_the_rules_are_written_beside_the_configuration(
    store: OneDriveConfigStore, tmp_path: Path
) -> None:
    write(store, tmp_path, SelectiveSync.only(["Work"]))
    sync_list = store.config_dir(ID) / SYNC_LIST_FILE_NAME
    assert sync_list.read_text().endswith("/Work\n")
    assert oct(sync_list.stat().st_mode & 0o777) == "0o600"

    write(store, tmp_path, SelectiveSync.everything_except("Videos"))
    assert not sync_list.exists()
    config = parse_config((store.config_dir(ID) / "config").read_text())
    assert config["skip_dir"] == "/Videos"

    write(store, tmp_path, SelectiveSync())
    assert "skip_dir" not in parse_config((store.config_dir(ID) / "config").read_text())


def test_a_change_is_noticed_only_once_the_client_has_synchronized(
    store: OneDriveConfigStore, tmp_path: Path
) -> None:
    # A new account: its first run uses the rules from the start.
    assert not write(store, tmp_path, SelectiveSync.only(["Work"])).selection_changed
    synced(store)
    # Never run successfully with these rules: they count as changed.
    result = write(store, tmp_path, SelectiveSync.only(["Work"]))
    assert result.selection_changed
    store.mark_selection_applied(ID, result.rules_signature)
    assert not write(store, tmp_path, SelectiveSync.only(["Work"])).selection_changed
    assert write(
        store, tmp_path, SelectiveSync.only(["Work", "Music"])
    ).selection_changed


def test_accounts_from_before_selections_count_as_applied(
    store: OneDriveConfigStore, tmp_path: Path
) -> None:
    write(store, tmp_path, SelectiveSync())
    synced(store)
    assert not write(store, tmp_path, SelectiveSync()).selection_changed
    assert write(
        store, tmp_path, SelectiveSync.everything_except("X")
    ).selection_changed
