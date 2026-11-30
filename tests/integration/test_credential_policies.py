"""The credential security policies, checked across the whole application.

Both accounts go through sign-in, synchronization, an expired sign-in and
removal, with real processes and the real stores, logging switched on and
the most permissive umask. The simulated engines deliberately print the
secrets they are given, the way a verbose or buggy engine might, so that
every path a secret could leak through is exercised:

1. on disk, a secret is only where it has to be (OneDrive's token in the
   client's own file; everything Google encrypted);
2. no secret is ever on a command line (readable by all users in /proc);
3. no secret is ever written to the log;
4. everything the application keeps is private to the user;
5. removing an account leaves no secret behind, on disk or in the keyring;
6. objects holding secrets never show them when printed.
"""

import base64
import binascii
import io
import logging
import os
import stat
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.accounts import (
    AccountDisconnection,
    AuthorizationResult,
    AuthorizationSession,
)
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    EngineInfo,
    OAuthClient,
    ProviderType,
    Secret,
    SyncState,
    SyncTarget,
    new_account_id,
)
from cloudsync_gui.infrastructure.credentials import KeyringCredentialStore
from cloudsync_gui.infrastructure.logs import (
    LOGGER_NAME,
    configure_logging,
    forget_known_secrets,
)
from cloudsync_gui.infrastructure.permissions import enforce_private_trees
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.processes import (
    FinishedCallback,
    OutputCallback,
    ProcessHandle,
    ProcessSpec,
    QtProcessRunner,
)
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.google_drive import (
    DriveScope,
    DriveSettings,
    GoogleAccessRevoker,
    GoogleDriveAccountCleanup,
    GoogleDriveAuthorization,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
    StorageResult,
    settings_for,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    REDIRECT_URI,
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveAccountCleanup,
    OneDriveAuthorization,
    OneDriveConfigStore,
    OneDriveProvider,
)
from tests.integration.test_qt_process_runner import wait_until
from tests.unit.infrastructure.test_keyring_store import DictBackend

ONEDRIVE_TOKEN = "M.C507_BAY.0.U.-ONEDRIVE-REFRESH-SECRET"
GOOGLE_ACCESS = "ya29.GOOGLE-ACCESS-SECRET"
GOOGLE_REFRESH = "1//GOOGLE-REFRESH-SECRET"
CLIENT = OAuthClient(
    client_id="123-policy.apps.googleusercontent.com",
    client_secret="GOCSPX-CLIENT-SECRET",
)

SIMULATED_ONEDRIVE = f"""#!{sys.executable}
import os, sys, time
arguments = sys.argv[1:]
confdir = arguments[arguments.index("--confdir") + 1]
token_file = os.path.join(confdir, "refresh_token")
if "--auth-files" in arguments:
    url_file, response_file = arguments[arguments.index("--auth-files") + 1].split(":")
    with open(url_file, "w") as file:
        file.write("https://login.microsoftonline.com/common/oauth2/v2.0/authorize")
    print("Waiting for --auth-files elements to be available.", flush=True)
    while not os.path.exists(response_file):
        time.sleep(0.02)
    response = open(response_file).read().strip()
    os.remove(url_file)
    os.remove(response_file)
    open(token_file, "w").write("{ONEDRIVE_TOKEN}")
    print("DEBUG: response was " + response, flush=True)
    sys.exit(0)
token = open(token_file).read()
print("Starting a sync with Microsoft OneDrive", flush=True)
print("Sync with Microsoft OneDrive is complete", flush=True)
print("ERROR: refresh_token " + token + " rejected. You will need to issue a "
      "--reauth and re-authorise this client.", file=sys.stderr, flush=True)
sys.exit(1)
"""

SIMULATED_RCLONE = f"""#!{sys.executable}
import json, os, sys
secret = os.environ.get("RCLONE_DRIVE_CLIENT_SECRET", "-")
password = os.environ.get("RCLONE_CONFIG_PASS", "-")
if "authorize" in sys.argv:
    print("NOTICE: Please go to the following link: "
          "http://127.0.0.1:53682/auth?state=abc", file=sys.stderr, flush=True)
    print("Paste the following into your remote machine --->")
    print(json.dumps({{"access_token": "{GOOGLE_ACCESS}",
                       "refresh_token": "{GOOGLE_REFRESH}"}}))
    print("<---End paste")
print("DEBUG: client secret " + secret + " config password " + password,
      file=sys.stderr, flush=True)
if "about" in sys.argv:
    print(json.dumps({{"total": 100, "used": 1, "free": 99}}))
"""


class RecordingRunner(QtProcessRunner):
    """The real runner, remembering exactly what it was asked to start."""

    def __init__(self) -> None:
        super().__init__()
        self.specs: list[ProcessSpec] = []

    def start(
        self,
        spec: ProcessSpec,
        *,
        on_finished: FinishedCallback,
        on_output: OutputCallback | None = None,
    ) -> ProcessHandle:
        self.specs.append(spec)
        return super().start(spec, on_finished=on_finished, on_output=on_output)


@dataclass
class World:
    root: Path
    app_roots: tuple[Path, ...]
    log_file: Path
    onedrive: Path
    rclone: Path
    runner: RecordingRunner
    keyring_backend: DictBackend
    accounts: TomlAccountRepository
    onedrive_configs: OneDriveConfigStore
    rclone_configs: RcloneConfigStore
    sync: SyncService
    google: GoogleDriveProvider
    disconnection: AccountDisconnection

    def keyring_values(self) -> list[str]:
        return list(self.keyring_backend.items.values())

    def every_secret(self) -> list[str]:
        """What must never leak: tokens, client secret, keyring passwords."""
        return [
            ONEDRIVE_TOKEN,
            GOOGLE_ACCESS,
            GOOGLE_REFRESH,
            CLIENT.client_secret,
            *self.keyring_values(),
        ]

    def files(self) -> list[Path]:
        return [
            path
            for root in self.app_roots
            for path in root.rglob("*")
            if path.is_file() and not path.is_symlink()
        ]

    def log_text(self) -> str:
        for handler in logging.getLogger(LOGGER_NAME).handlers:
            handler.flush()
        return self.log_file.read_text(encoding="utf-8")


def decodings(argument: str) -> list[str]:
    """The argument, and what it says if it is base64 (as rclone's options are)."""
    forms = [argument]
    for decode in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            padded = argument + "=" * (-len(argument) % 4)
            forms.append(decode(padded).decode("utf-8"))
        except binascii.Error, ValueError:
            pass
    return forms


def executable(path: Path, script: str) -> Path:
    path.write_text(script)
    path.chmod(0o755)
    return path


@pytest.fixture
def world(qapp: QCoreApplication, tmp_path: Path) -> Iterator[World]:
    previous_umask = os.umask(0)
    forget_known_secrets()
    app_roots = (tmp_path / "config", tmp_path / "state", tmp_path / "cache")
    log_file = tmp_path / "state" / "logs" / "cloudsync-gui.log"
    configure_logging(log_file, level=logging.DEBUG, stream=io.StringIO())

    onedrive = executable(tmp_path / "bin-onedrive", SIMULATED_ONEDRIVE)
    rclone = executable(tmp_path / "bin-rclone", SIMULATED_RCLONE)
    runner = RecordingRunner()
    backend = DictBackend()
    keyring = KeyringCredentialStore(lambda: backend)
    accounts = TomlAccountRepository(tmp_path / "config" / "accounts.toml")
    onedrive_configs = OneDriveConfigStore(tmp_path / "config" / "onedrive")
    rclone_configs = RcloneConfigStore(
        tmp_path / "config" / "rclone",
        tmp_path / "state" / "rclone",
        tmp_path / "cache" / "rclone",
        credentials=keyring,
    )
    onedrive_info = EngineInfo(name="onedrive", installed=True, version="v2.5.12")
    rclone_info = EngineInfo(name="rclone", installed=True, version="v1.76.0")
    google = GoogleDriveProvider(
        runner,
        rclone_configs,
        detect=lambda: RcloneDetection(info=rclone_info, executable=rclone),
    )
    factory = ProviderFactory()
    factory.register(
        ProviderType.ONEDRIVE,
        lambda: OneDriveProvider(
            runner,
            onedrive_configs,
            detect=lambda: ClientDetection(info=onedrive_info, executable=onedrive),
            protected_folders=app_roots,
        ),
    )
    factory.register(ProviderType.GOOGLE_DRIVE, lambda: google)
    sync = SyncService(factory.get)

    def post(
        url: str, form: dict[str, str], done: Callable[[int | None], None]
    ) -> None:
        done(200)

    disconnection = AccountDisconnection(
        repository=accounts,
        status_of=sync.status,
        cleanups={
            ProviderType.ONEDRIVE: OneDriveAccountCleanup(onedrive_configs),
            ProviderType.GOOGLE_DRIVE: GoogleDriveAccountCleanup(rclone_configs),
        },
        revokers={ProviderType.GOOGLE_DRIVE: GoogleAccessRevoker(rclone_configs, post)},
        credentials=keyring,
    )
    yield World(
        tmp_path,
        app_roots,
        log_file,
        onedrive,
        rclone,
        runner,
        backend,
        accounts,
        onedrive_configs,
        rclone_configs,
        sync,
        google,
        disconnection,
    )
    runner.shutdown(grace_period=1)
    for handler in list(logging.getLogger(LOGGER_NAME).handlers):
        logging.getLogger(LOGGER_NAME).removeHandler(handler)
        handler.close()
    forget_known_secrets()
    os.umask(previous_umask)


def profile_for(world: World, provider: ProviderType) -> AccountProfile:
    folder = world.root / "home" / provider.value
    folder.mkdir(parents=True)
    account = CloudAccount(
        id=new_account_id(provider),
        display_name=provider.value,
        provider=provider,
        sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
    )
    return AccountProfile(account=account, created_at=datetime.now(UTC))


def sign_in(session: AuthorizationSession, response: str | None) -> None:
    urls: list[str] = []
    results: list[AuthorizationResult] = []
    session.start(on_url=urls.append, on_finished=results.append)
    if response is not None:
        wait_until(lambda: bool(urls))
        session.submit_response(response)
    wait_until(lambda: bool(results))
    assert results[0].signed_in, results[0]


@pytest.fixture
def lived(world: World) -> tuple[World, AccountProfile, AccountProfile]:
    """Both accounts after sign-in, a sync, an expired sign-in and a query."""
    onedrive = profile_for(world, ProviderType.ONEDRIVE)
    google = profile_for(world, ProviderType.GOOGLE_DRIVE)
    for profile in (onedrive, google):
        world.accounts.save(profile)
    world.rclone_configs.write(google.id, settings_for(google.account, CLIENT))

    sign_in(
        OneDriveAuthorization(
            onedrive.account,
            runner=world.runner,
            config_store=world.onedrive_configs,
            executable=world.onedrive,
        ),
        f"{REDIRECT_URI}?code=M.C507_ONE-TIME-CODE",
    )
    sign_in(
        GoogleDriveAuthorization(
            google.account,
            runner=world.runner,
            config_store=world.rclone_configs,
            executable=world.rclone,
        ),
        None,
    )

    # The first two-way run (confirmed) is the first to reach the client.
    world.sync.reconcile(onedrive.account, confirmed=True)
    wait_until(lambda: world.sync.status(onedrive.account).state is SyncState.ERROR)
    assert world.sync.status(onedrive.account).sign_in_required

    storage: list[StorageResult] = []
    world.google.fetch_storage(google.account, storage.append)
    wait_until(lambda: bool(storage))
    assert storage[0].usage is not None
    return world, onedrive, google


def test_secrets_on_disk_only_where_they_must_be(
    lived: tuple[World, AccountProfile, AccountProfile],
) -> None:
    world, onedrive, _ = lived
    onedrive_token_file = (
        world.onedrive_configs.config_dir(onedrive.id) / TOKEN_FILE_NAME
    )
    assert world.keyring_values(), "the Google configuration password is in the keyring"
    for path in world.files():
        text = path.read_bytes().decode("utf-8", errors="replace")
        for secret in world.every_secret():
            if secret == ONEDRIVE_TOKEN and path == onedrive_token_file:
                continue  # The OneDrive client only reads it from there.
            assert secret not in text, f"{secret[:12]}… found in {path}"
    assert "M.C507_ONE-TIME-CODE" not in "".join(
        p.read_text(errors="replace") for p in world.files()
    )


def test_no_secret_on_any_command_line(
    lived: tuple[World, AccountProfile, AccountProfile],
) -> None:
    world, _, _ = lived
    assert len(world.runner.specs) >= 4
    for spec in world.runner.specs:
        readable = [str(spec.program)]
        for argument in spec.arguments:
            readable.extend(decodings(argument))
        command_line = " ".join(readable)
        for secret in world.every_secret():
            assert secret not in command_line
        for value in spec.environment.values():
            for secret in world.every_secret():
                assert secret not in value
        assert all(isinstance(v, Secret) for v in spec.secret_environment.values())
        if spec.program == world.rclone:
            assert spec.removed_environment_prefixes == ("RCLONE_",)


def test_no_secret_in_the_log(
    lived: tuple[World, AccountProfile, AccountProfile],
) -> None:
    world, _, _ = lived
    log = world.log_text()
    assert "Starting" in log and "bin-rclone ended" in log
    for secret in [*world.every_secret(), "M.C507_ONE-TIME-CODE"]:
        assert secret not in log, f"{secret[:12]}… found in the log"


def test_everything_kept_is_private(
    lived: tuple[World, AccountProfile, AccountProfile],
) -> None:
    world, _, _ = lived
    written_by_the_application = [
        world.accounts.path,
        *world.root.glob("config/onedrive/*/config"),
        *world.root.glob("config/rclone/*/rclone.conf"),
        world.log_file,
    ]
    for path in written_by_the_application:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600, path
    # Engines create files with the default mode; the start-up check
    # (as in main.py) makes those private as well.
    enforce_private_trees(world.app_roots)
    for root in (root for root in world.app_roots if root.exists()):
        for path in [root, *root.rglob("*")]:
            expected = 0o700 if path.is_dir() else 0o600
            assert stat.S_IMODE(path.lstat().st_mode) & 0o077 == 0, path
            if path.is_dir():
                assert stat.S_IMODE(path.lstat().st_mode) == expected, path


def test_removal_leaves_no_secret_behind(
    lived: tuple[World, AccountProfile, AccountProfile],
) -> None:
    world, onedrive, google = lived
    secrets = world.every_secret()
    world.disconnection.disconnect(onedrive)
    world.disconnection.disconnect(google, revoke_access=True)

    assert world.keyring_backend.items == {}
    assert world.accounts.list_all() == []
    for path in world.files():
        text = path.read_text(errors="replace")
        for secret in secrets:
            assert secret not in text, f"{secret[:12]}… left in {path}"
    assert not world.onedrive_configs.config_dir(onedrive.id).exists()
    assert not world.rclone_configs.config_file(google.id).exists()


def test_objects_holding_secrets_never_show_them(tmp_path: Path) -> None:
    password = Secret("keyring-password-value")
    holders: list[object] = [
        password,
        CLIENT,
        DriveSettings.with_client(DriveScope.FULL, CLIENT),
        ProcessSpec(
            program=Path("/usr/bin/rclone"),
            secret_environment={"RCLONE_CONFIG_PASS": password},
        ),
        RcloneConfigStore(tmp_path / "c", tmp_path / "s", tmp_path / "k").files(
            new_account_id(ProviderType.GOOGLE_DRIVE)
        ),
    ]
    for holder in holders:
        for text in (repr(holder), str(holder)):
            assert "keyring-password-value" not in text
            assert CLIENT.client_secret not in text
