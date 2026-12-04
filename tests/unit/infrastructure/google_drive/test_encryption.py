"""rclone's encrypted configuration format, and the store that uses it."""

import shutil
import subprocess
from pathlib import Path

import pytest

from cloudsync_gui.application.accounts import AuthorizationResult
from cloudsync_gui.domain.contracts import (
    CredentialAccessDeniedError,
    CredentialStoreUnavailableError,
)
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    CredentialKey,
    CredentialKind,
    OAuthClient,
    Secret,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    CONFIG_PASSWORD_VARIABLE,
    DriveScope,
    DriveSettings,
    GoogleDriveAuthorization,
    GoogleDriveCommandBuilder,
    GoogleDriveProvider,
    RcloneConfigAccessError,
    RcloneConfigStore,
    StorageResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.encryption import (
    ConfigDecryptionError,
    decrypt_config,
    encrypt_config,
    is_encrypted,
)
from tests.fakes import FakeProcessRunner, InMemoryCredentialStore
from tests.unit.infrastructure.google_drive.test_provider import USABLE

# Written by rclone v1.76.0 itself ("rclone config encryption set") from a
# configuration with made-up values, under the password "pw-Xyz123".
RCLONE_V1_76_FILE = """# Encrypted rclone configuration File

RCLONE_ENCRYPT_V0:
AxmppZxpD0X3J+VWCoWAky79GMHuVjODOI+IonjNlIISIqqux2nTU1VEVtz7ivDcnTUOgGSFtegqEzfee\
Db2oG6a2gaauFAdctZAjFdbd8oxV07+WwGAMBugO+mKQk8OF/TLTeMTS2ttcDK4UKptYZc2rqrQMDAVqEXH\
e3D9UNUe65nZZG5EYPK4jPNPrc6IZyfzfI0HrrexIgb0NV3Mm7a6C0EPijUQJuK+xbk/qKHep3hFf9WxPik\
TAbBBdWx39+HgjecU0vlicz6g/sj9udW1fqT9C6m9kJxEWB0qBBo2gzlW+ihUT1AcPsv6Nm7+HQyBuHUS/L\
QgWJ/7nQ=="""
RCLONE_PASSWORD = Secret("pw-Xyz123")

ACCOUNT = AccountId("google_drive-enc")
PASSWORD_KEY = CredentialKey(ACCOUNT, CredentialKind.RCLONE_CONFIG_PASSWORD)
TOKEN = '{"access_token":"ya29.SECRET","refresh_token":"1//REFRESH%x"}'
CLIENT = OAuthClient(
    client_id="123-abc.apps.googleusercontent.com", client_secret="GOCSPX-S"
)


# --- the format ---------------------------------------------------------------


def test_reads_a_file_written_by_rclone() -> None:
    plain = decrypt_config(RCLONE_V1_76_FILE, RCLONE_PASSWORD)
    assert plain.startswith("[gdrive]\ntype = drive\nscope = drive\n")
    assert "client_secret = GOCSPX-SECRET" in plain
    assert '"refresh_token":"1//REFRESH"' in plain


def test_round_trip_and_fresh_nonce_each_time() -> None:
    plain = "[gdrive]\ntype = drive\nă = î\n"
    first = encrypt_config(plain, Secret("p"))
    second = encrypt_config(plain, Secret("p"))
    assert first != second
    assert decrypt_config(first, Secret("p")) == plain
    assert first.startswith(
        "# Encrypted rclone configuration File\n\nRCLONE_ENCRYPT_V0:\n"
    )
    assert is_encrypted(first)
    assert not is_encrypted(plain)


@pytest.mark.parametrize(
    "text",
    [
        "[gdrive]\ntype = drive\n",
        "RCLONE_ENCRYPT_V0:\nnot base64 !!!",
        "RCLONE_ENCRYPT_V0:\nAAAA",
        RCLONE_V1_76_FILE[:-12] + "AAAAAAAAAA==",
    ],
)
def test_damaged_or_plain_text_is_refused(text: str) -> None:
    with pytest.raises(ConfigDecryptionError):
        decrypt_config(text, RCLONE_PASSWORD)


def test_wrong_password_is_refused() -> None:
    with pytest.raises(ConfigDecryptionError, match="wrong password"):
        decrypt_config(RCLONE_V1_76_FILE, Secret("guess"))


# --- the store ------------------------------------------------------------------


@pytest.fixture
def keyring() -> InMemoryCredentialStore:
    return InMemoryCredentialStore()


def make_store(
    tmp_path: Path, credentials: InMemoryCredentialStore | None
) -> RcloneConfigStore:
    return RcloneConfigStore(
        tmp_path / "config",
        tmp_path / "state",
        tmp_path / "cache",
        credentials=credentials,
    )


def signed_in(store: RcloneConfigStore) -> None:
    store.write(ACCOUNT, DriveSettings.with_client(DriveScope.FULL, CLIENT))
    store.save_token(ACCOUNT, TOKEN)


def test_nothing_secret_is_ever_on_disk_in_clear(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    store = make_store(tmp_path, keyring)
    signed_in(store)
    text = store.config_file(ACCOUNT).read_text()
    for secret in ("ya29", "REFRESH", "GOCSPX", "[gdrive]", "token"):
        assert secret not in text
    assert store.is_encrypted(ACCOUNT)
    assert store.config_file(ACCOUNT).stat().st_mode & 0o777 == 0o600
    assert not any(
        p.name.endswith(".tmp") for p in store.config_file(ACCOUNT).parent.iterdir()
    )


def test_everything_reads_back_through_the_encryption(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    store = make_store(tmp_path, keyring)
    signed_in(store)
    assert store.has_token(ACCOUNT)
    assert store.client(ACCOUNT) == CLIENT
    assert store.refresh_token(ACCOUNT) == "1//REFRESH%x"


def test_one_strong_random_password_per_account(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    store = make_store(tmp_path, keyring)
    signed_in(store)
    other = AccountId("google_drive-other")
    store.write(other, DriveSettings())
    first = keyring.get(PASSWORD_KEY)
    second = keyring.get(CredentialKey(other, CredentialKind.RCLONE_CONFIG_PASSWORD))
    assert first is not None and second is not None
    assert first != second
    assert len(first.reveal()) >= 40
    store.write(ACCOUNT, DriveSettings())
    assert keyring.get(PASSWORD_KEY) == first


def test_plain_file_from_before_is_encrypted_on_next_write(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    signed_in(make_store(tmp_path, None))
    store = make_store(tmp_path, keyring)
    assert not store.is_encrypted(ACCOUNT)
    assert store.has_token(ACCOUNT)
    store.write(ACCOUNT, DriveSettings())
    assert store.is_encrypted(ACCOUNT)
    assert store.refresh_token(ACCOUNT) == "1//REFRESH%x"


def test_without_keyring_the_file_stays_plain(tmp_path: Path) -> None:
    class NoKeyring(InMemoryCredentialStore):
        def get(self, key: CredentialKey) -> Secret | None:
            raise CredentialStoreUnavailableError("no Secret Service")

    store = make_store(tmp_path, NoKeyring())
    signed_in(store)
    assert not store.is_encrypted(ACCOUNT)
    assert store.has_token(ACCOUNT)
    assert store.files(ACCOUNT).config_password is None


def test_locked_keyring_never_downgrades_an_encrypted_file(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    signed_in(make_store(tmp_path, keyring))
    before = (tmp_path / "config" / ACCOUNT / "rclone.conf").read_text()

    class Locked(InMemoryCredentialStore):
        def get(self, key: CredentialKey) -> Secret | None:
            raise CredentialAccessDeniedError("locked")

    store = make_store(tmp_path, Locked())
    with pytest.raises(RcloneConfigAccessError, match="could not be used"):
        store.write(ACCOUNT, DriveSettings())
    with pytest.raises(RcloneConfigAccessError):
        store.has_token(ACCOUNT)
    with pytest.raises(RcloneConfigAccessError):
        store.files(ACCOUNT)
    assert store.config_file(ACCOUNT).read_text() == before


def test_lost_password_means_signing_in_again(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    store = make_store(tmp_path, keyring)
    signed_in(store)
    keyring.delete(PASSWORD_KEY)  # e.g. the keyring was reset
    assert not store.has_token(ACCOUNT)
    with pytest.raises(RcloneConfigAccessError, match="sign in again"):
        store.files(ACCOUNT)
    store.write(ACCOUNT, DriveSettings())
    assert store.is_encrypted(ACCOUNT)
    assert keyring.get(PASSWORD_KEY) is not None
    assert not store.has_token(ACCOUNT)


def test_password_reaches_rclone_only_through_the_environment(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    store = make_store(tmp_path, keyring)
    signed_in(store)
    files = store.files(ACCOUNT)
    spec = GoogleDriveCommandBuilder(Path("/usr/bin/rclone")).about(files)
    password = keyring.get(PASSWORD_KEY)
    assert password is not None
    assert spec.secret_environment == {CONFIG_PASSWORD_VARIABLE: password}
    assert password.reveal() not in " ".join(spec.arguments)
    assert password.reveal() not in repr(spec)
    assert password.reveal() not in spec.display_command()


# --- against the real rclone, when it is installed -----------------------------

RCLONE = shutil.which("rclone")
needs_rclone = pytest.mark.skipif(RCLONE is None, reason="rclone missing")


def run_rclone(tmp_path: Path, store: RcloneConfigStore, *arguments: str) -> str:
    files = store.files(ACCOUNT)
    assert files.config_password is not None
    assert RCLONE is not None
    result = subprocess.run(
        [
            RCLONE,  # by its full path: the PATH given below is cut down
            "--config",
            str(files.config_file),
            "--cache-dir",
            str(files.cache_dir),
            "--ask-password=false",
            *arguments,
        ],
        env={
            "HOME": str(tmp_path),
            "PATH": "/usr/bin:/bin",
            CONFIG_PASSWORD_VARIABLE: files.config_password.reveal(),
        },
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
        stdin=subprocess.DEVNULL,
    )
    return result.stdout


@needs_rclone
def test_real_rclone_reads_what_the_store_wrote(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    store = make_store(tmp_path, keyring)
    signed_in(store)
    dump = run_rclone(tmp_path, store, "config", "dump")
    assert '"client_id": "123-abc.apps.googleusercontent.com"' in dump
    assert "1//REFRESH%x" in dump


@needs_rclone
def test_store_reads_what_real_rclone_rewrote(
    tmp_path: Path, keyring: InMemoryCredentialStore
) -> None:
    store = make_store(tmp_path, keyring)
    signed_in(store)
    run_rclone(
        tmp_path,
        store,
        "config",
        "update",
        "gdrive",
        "root_folder_id=abc",
        "--non-interactive",
    )
    assert store.is_encrypted(ACCOUNT)
    assert store.refresh_token(ACCOUNT) == "1//REFRESH%x"
    assert store.client(ACCOUNT) == CLIENT


# --- a locked keyring is explained, never a crash --------------------------


class LockedAfterSignIn(InMemoryCredentialStore):
    locked = False

    def get(self, key: CredentialKey) -> Secret | None:
        if self.locked:
            raise CredentialAccessDeniedError("locked")
        return super().get(key)


def test_storage_query_explains_a_locked_keyring(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    keyring = LockedAfterSignIn()
    store = make_store(tmp_path, keyring)
    store.write(google_account.id, DriveSettings())
    store.save_token(google_account.id, TOKEN)
    keyring.locked = True
    runner = FakeProcessRunner()
    provider = GoogleDriveProvider(runner, store, detect=lambda: USABLE)
    results: list[StorageResult] = []
    provider.fetch_storage(google_account, results.append)
    assert results[0].usage is None
    assert "could not be used" in (results[0].error or "")
    assert runner.runs == []


def test_sign_in_explains_a_locked_keyring(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    keyring = LockedAfterSignIn()
    keyring.locked = True
    runner = FakeProcessRunner()
    session = GoogleDriveAuthorization(
        google_account,
        runner=runner,
        config_store=make_store(tmp_path, keyring),
        executable=Path("/usr/bin/rclone"),
    )
    results: list[AuthorizationResult] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    assert not results[0].signed_in
    assert "could not be used" in (results[0].message or "")
    assert runner.runs == []
