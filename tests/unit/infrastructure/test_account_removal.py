"""Deleting an account's data: only the application's own, never the files."""

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.application.accounts import AccountDisconnection, RevocationResult
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.locations import remove_account_directory
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.providers.google_drive import (
    REVOKE_URL,
    DriveSettings,
    GoogleAccessRevoker,
    GoogleDriveAccountCleanup,
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    OneDriveAccountCleanup,
    OneDriveConfig,
    OneDriveConfigStore,
)

TOKEN = json.dumps({"access_token": "a", "refresh_token": "1//refresh"})


# --- remove_account_directory ------------------------------------------------


def test_removes_the_directory_and_its_contents(tmp_path: Path) -> None:
    (tmp_path / "acc" / "sub").mkdir(parents=True)
    (tmp_path / "acc" / "sub" / "file").write_text("x")
    (tmp_path / "other").mkdir()
    remove_account_directory(tmp_path, "acc")
    assert not (tmp_path / "acc").exists()
    assert (tmp_path / "other").exists()


def test_missing_directory_is_fine(tmp_path: Path) -> None:
    remove_account_directory(tmp_path, "acc")


def test_link_is_removed_but_not_what_it_points_to(tmp_path: Path) -> None:
    documents = tmp_path / "Documents"
    documents.mkdir()
    (documents / "thesis.docx").write_text("precious")
    root = tmp_path / "root"
    root.mkdir()
    (root / "acc").symlink_to(documents)
    remove_account_directory(root, "acc")
    assert not (root / "acc").exists()
    assert (documents / "thesis.docx").read_text() == "precious"


def test_links_inside_are_not_followed(tmp_path: Path) -> None:
    documents = tmp_path / "Documents"
    documents.mkdir()
    (documents / "thesis.docx").write_text("precious")
    (tmp_path / "root" / "acc").mkdir(parents=True)
    (tmp_path / "root" / "acc" / "link").symlink_to(documents)
    remove_account_directory(tmp_path / "root", "acc")
    assert (documents / "thesis.docx").read_text() == "precious"


@pytest.mark.parametrize("account_id", ["", ".", "..", "../x", "a/b", "a b"])
def test_unsafe_ids_are_refused(tmp_path: Path, account_id: str) -> None:
    with pytest.raises(ValueError):
        remove_account_directory(tmp_path, account_id)


@pytest.mark.parametrize("root", [Path("/"), Path("relative")])
def test_unsafe_roots_are_refused(root: Path) -> None:
    with pytest.raises(ValueError):
        remove_account_directory(root, "acc")


# --- the stores -----------------------------------------------------------


def test_onedrive_removal_keeps_the_sync_folder(tmp_path: Path) -> None:
    store = OneDriveConfigStore(tmp_path / "config")
    sync_dir = tmp_path / "OneDrive"
    sync_dir.mkdir()
    (sync_dir / "notes.txt").write_text("mine")
    written = store.write(AccountId("a"), OneDriveConfig(sync_dir=sync_dir))
    (written.config_dir / TOKEN_FILE_NAME).write_text("token")
    store.write(AccountId("b"), OneDriveConfig(sync_dir=tmp_path / "Other"))

    store.remove(AccountId("a"))
    assert not written.config_dir.exists()
    assert store.config_dir(AccountId("b")).exists()
    assert (sync_dir / "notes.txt").read_text() == "mine"


def rclone_store(tmp_path: Path) -> RcloneConfigStore:
    return RcloneConfigStore(
        tmp_path / "config", tmp_path / "state", tmp_path / "cache"
    )


def test_rclone_removal_deletes_config_cache_and_state(tmp_path: Path) -> None:
    store = rclone_store(tmp_path)
    for account in (AccountId("a"), AccountId("b")):
        store.write(account, DriveSettings())
        store.cache_dir(account).mkdir(parents=True)
        store.workdir(account).mkdir(parents=True)

    store.remove(AccountId("a"))
    assert not store.config_file(AccountId("a")).parent.exists()
    assert not store.cache_dir(AccountId("a")).exists()
    assert not store.workdir(AccountId("a")).parent.exists()
    assert store.config_file(AccountId("b")).exists()
    assert store.workdir(AccountId("b")).exists()


@pytest.mark.parametrize(
    ("token", "expected"),
    [
        (TOKEN, "1//refresh"),
        (json.dumps({"access_token": "a"}), None),
        ("not json", None),
        (None, None),
    ],
)
def test_refresh_token(tmp_path: Path, token: str | None, expected: str | None) -> None:
    store = rclone_store(tmp_path)
    store.write(AccountId("a"), DriveSettings())
    if token is not None:
        store.save_token(AccountId("a"), token)
    assert store.refresh_token(AccountId("a")) == expected


# --- revocation -------------------------------------------------------------


class FakePoster:
    def __init__(self) -> None:
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.callbacks: list[Callable[[int | None], None]] = []

    def __call__(
        self, url: str, form: dict[str, str], on_done: Callable[[int | None], None]
    ) -> None:
        self.requests.append((url, form))
        self.callbacks.append(on_done)


def test_revocation_sends_the_refresh_token(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    store = rclone_store(tmp_path)
    store.write(google_account.id, DriveSettings())
    store.save_token(google_account.id, TOKEN)
    poster = FakePoster()
    results: list[RevocationResult] = []
    GoogleAccessRevoker(store, poster).revoke(google_account, results.append)
    assert poster.requests == [(REVOKE_URL, {"token": "1//refresh"})]
    assert results == []


@pytest.mark.parametrize(
    ("status", "revoked", "words"),
    [
        (200, True, "was revoked"),
        (400, True, "already ended"),
        (503, False, "myaccount.google.com/permissions"),
        (None, False, "could not be reached"),
    ],
)
def test_revocation_outcomes(
    tmp_path: Path,
    google_account: CloudAccount,
    status: int | None,
    revoked: bool,
    words: str,
) -> None:
    store = rclone_store(tmp_path)
    store.write(google_account.id, DriveSettings())
    store.save_token(google_account.id, TOKEN)
    poster = FakePoster()
    results: list[RevocationResult] = []
    GoogleAccessRevoker(store, poster).revoke(google_account, results.append)
    poster.callbacks[0](status)
    assert results[0].revoked is revoked
    assert words in results[0].message


def test_nothing_to_revoke_without_a_token(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    poster = FakePoster()
    results: list[RevocationResult] = []
    GoogleAccessRevoker(rclone_store(tmp_path), poster).revoke(
        google_account, results.append
    )
    assert poster.requests == []
    assert results[0].revoked is False


# --- the whole use case with real files -------------------------------------


def test_disconnecting_keeps_every_file_of_the_user(tmp_path: Path) -> None:
    folder = tmp_path / "GoogleDrive"
    (folder / "Thesis").mkdir(parents=True)
    (folder / "Thesis" / "chapter1.docx").write_text("precious")
    account = CloudAccount(
        id=AccountId("google_drive-1"),
        display_name="Work",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
    )
    profile = AccountProfile(account=account, created_at=datetime.now(UTC))
    repository = TomlAccountRepository(tmp_path / "accounts.toml")
    repository.save(profile)
    rclone = rclone_store(tmp_path)
    rclone.write(account.id, DriveSettings())
    rclone.save_token(account.id, TOKEN)
    poster = FakePoster()

    disconnection = AccountDisconnection(
        repository=repository,
        status_of=lambda acc: SyncStatus(account_id=acc.id),
        cleanups={
            ProviderType.GOOGLE_DRIVE: GoogleDriveAccountCleanup(rclone),
            ProviderType.ONEDRIVE: OneDriveAccountCleanup(
                OneDriveConfigStore(tmp_path / "onedrive")
            ),
        },
        revokers={ProviderType.GOOGLE_DRIVE: GoogleAccessRevoker(rclone, poster)},
    )
    disconnection.disconnect(profile, revoke_access=True)

    assert (folder / "Thesis" / "chapter1.docx").read_text() == "precious"
    assert not rclone.config_file(account.id).exists()
    assert TomlAccountRepository(tmp_path / "accounts.toml").list_all() == []
    # The token was read before its file was deleted.
    assert poster.requests == [(REVOKE_URL, {"token": "1//refresh"})]
