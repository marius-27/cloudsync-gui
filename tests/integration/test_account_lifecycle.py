"""The whole life of an account, through every layer, with simulated engines.

Create -> save -> sign in -> restart -> synchronize -> refuse removal while
syncing -> stop -> remove. Real files, real processes (QtProcessRunner) and
the real stores are used; only the engines are small scripts that behave
like onedrive v2.5.12 and rclone v1.76.0 were observed to. No account at
Microsoft or Google is involved and nothing leaves the temporary folder.
"""

import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.accounts import (
    AccountDisconnection,
    AccountStillSyncingError,
    AuthorizationResult,
    AuthorizationSession,
    RevocationResult,
)
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    CredentialKey,
    CredentialKind,
    EngineInfo,
    OAuthClient,
    ProviderType,
    SyncState,
    SyncTarget,
    new_account_id,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.google_drive import (
    REVOKE_URL,
    GoogleAccessRevoker,
    GoogleDriveAccountCleanup,
    GoogleDriveAuthorization,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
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
from tests.fakes import InMemoryCredentialStore
from tests.integration.test_qt_process_runner import wait_until

SIMULATED_ONEDRIVE = f"""#!{sys.executable}
import os, sys, time
arguments = sys.argv[1:]
confdir = arguments[arguments.index("--confdir") + 1]
if "--auth-files" in arguments:
    url_file, response_file = arguments[arguments.index("--auth-files") + 1].split(":")
    with open(url_file, "w") as file:
        file.write("https://login.microsoftonline.com/common/oauth2/v2.0/authorize")
    print("Waiting for --auth-files elements to be available.", flush=True)
    while not os.path.exists(response_file):
        time.sleep(0.02)
    os.remove(url_file)
    os.remove(response_file)
    with open(os.path.join(confdir, "refresh_token"), "w") as file:
        file.write("token")
    sys.exit(0)
assert "--monitor" in arguments or "--sync" in arguments
assert os.path.exists(os.path.join(confdir, "refresh_token"))
# Like the client, which creates its database on its first run.
import sqlite3
database = sqlite3.connect(os.path.join(confdir, "items.sqlite3"))
database.execute("CREATE TABLE IF NOT EXISTS item (driveId TEXT, id TEXT)")
database.close()
print("Starting a sync with Microsoft OneDrive", flush=True)
print("Sync with Microsoft OneDrive is complete", flush=True)
if "--monitor" in arguments:
    time.sleep(60)
"""

SIMULATED_RCLONE = f"""#!{sys.executable}
import json, sys
assert "authorize" in sys.argv
print("NOTICE: Please go to the following link: "
      "http://127.0.0.1:53682/auth?state=abc", file=sys.stderr, flush=True)
print("Paste the following into your remote machine --->")
print(json.dumps({{"access_token": "a", "refresh_token": "1//r", "expiry": "x"}}))
print("<---End paste")
"""

ONEDRIVE_INFO = EngineInfo(name="onedrive", installed=True, version="v2.5.12")
RCLONE_INFO = EngineInfo(name="rclone", installed=True, version="v1.76.0")


@dataclass
class Application:
    """What main.py wires together, pointed at a temporary folder."""

    root: Path
    onedrive: Path
    rclone: Path
    runner: QtProcessRunner
    accounts: TomlAccountRepository
    onedrive_configs: OneDriveConfigStore
    rclone_configs: RcloneConfigStore
    sync: SyncService
    disconnection: AccountDisconnection
    revocations: list[tuple[str, dict[str, str]]]
    keyring: InMemoryCredentialStore

    def restart_repository(self) -> TomlAccountRepository:
        return TomlAccountRepository(self.accounts.path)


def executable(path: Path, script: str) -> Path:
    path.write_text(script)
    path.chmod(0o755)
    return path


@pytest.fixture
def app(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Application]:
    onedrive = executable(tmp_path / "onedrive", SIMULATED_ONEDRIVE)
    rclone = executable(tmp_path / "rclone", SIMULATED_RCLONE)
    runner = QtProcessRunner()
    accounts = TomlAccountRepository(tmp_path / "config" / "accounts.toml")
    onedrive_configs = OneDriveConfigStore(tmp_path / "config" / "onedrive")
    keyring = InMemoryCredentialStore()
    rclone_configs = RcloneConfigStore(
        tmp_path / "config" / "rclone",
        tmp_path / "state",
        tmp_path / "cache",
        credentials=keyring,
    )
    factory = ProviderFactory()
    factory.register(
        ProviderType.ONEDRIVE,
        lambda: OneDriveProvider(
            runner,
            onedrive_configs,
            detect=lambda: ClientDetection(info=ONEDRIVE_INFO, executable=onedrive),
            protected_folders=(tmp_path / "config",),
        ),
    )
    factory.register(
        ProviderType.GOOGLE_DRIVE,
        lambda: GoogleDriveProvider(
            runner,
            rclone_configs,
            detect=lambda: RcloneDetection(info=RCLONE_INFO, executable=rclone),
        ),
    )
    sync = SyncService(factory.get)
    revocations: list[tuple[str, dict[str, str]]] = []

    def post(
        url: str, form: dict[str, str], on_done: Callable[[int | None], None]
    ) -> None:
        revocations.append((url, form))
        on_done(200)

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
    application = Application(
        tmp_path,
        onedrive,
        rclone,
        runner,
        accounts,
        onedrive_configs,
        rclone_configs,
        sync,
        disconnection,
        revocations,
        keyring,
    )
    yield application
    # Even when a test fails half-way, no simulated engine outlives it.
    runner.shutdown(grace_period=1)


def new_profile(app: Application, provider: ProviderType, name: str) -> AccountProfile:
    """What the wizard produces, with a folder that already holds user files."""
    folder = app.root / "home" / name
    (folder / "Thesis").mkdir(parents=True)
    (folder / "Thesis" / "chapter1.docx").write_text(f"{name}'s work")
    account = CloudAccount(
        id=new_account_id(provider),
        display_name=name,
        provider=provider,
        sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
    )
    return AccountProfile(account=account, created_at=datetime.now(UTC))


def sign_in(session: AuthorizationSession, response: str | None) -> AuthorizationResult:
    urls: list[str] = []
    results: list[AuthorizationResult] = []
    session.start(on_url=urls.append, on_finished=results.append)
    if response is not None:
        wait_until(lambda: bool(urls))
        session.submit_response(response)
    wait_until(lambda: bool(results))
    return results[0]


def user_files_intact(profile: AccountProfile) -> bool:
    document = profile.account.sync_target.local_path / "Thesis" / "chapter1.docx"
    return document.read_text() == f"{profile.display_name}'s work"


def test_onedrive_account_from_creation_to_removal(app: Application) -> None:
    personal = new_profile(app, ProviderType.ONEDRIVE, "Personal")
    work = new_profile(app, ProviderType.ONEDRIVE, "Work")
    app.accounts.save(personal)
    app.accounts.save(work)

    for profile in (personal, work):
        session = OneDriveAuthorization(
            profile.account,
            runner=app.runner,
            config_store=app.onedrive_configs,
            executable=app.onedrive,
        )
        assert sign_in(session, f"{REDIRECT_URI}?code=ok").signed_in

    # Two accounts of the same service never share a configuration.
    personal_dir = app.onedrive_configs.config_dir(personal.id)
    work_dir = app.onedrive_configs.config_dir(work.id)
    assert personal_dir != work_dir
    assert (personal_dir / TOKEN_FILE_NAME).exists()
    assert (work_dir / TOKEN_FILE_NAME).exists()

    # After a restart the profiles come back as they were.
    assert app.restart_repository().list_all() == [personal, work]

    # The first two-way run is confirmed, then it can run continuously.
    app.sync.reconcile(personal.account, confirmed=True)
    wait_until(lambda: not app.sync.status(personal.account).is_active)
    assert app.sync.status(personal.account).state is SyncState.STOPPED
    app.sync.start(personal.account)
    wait_until(lambda: app.sync.status(personal.account).state is SyncState.IDLE)
    with pytest.raises(AccountStillSyncingError):
        app.disconnection.disconnect(personal)
    assert app.accounts.get(personal.id) == personal
    assert (personal_dir / TOKEN_FILE_NAME).exists()

    app.sync.stop(personal.account)
    wait_until(lambda: app.sync.status(personal.account).state is SyncState.STOPPED)
    app.disconnection.disconnect(personal)

    assert not personal_dir.exists()
    assert app.restart_repository().list_all() == [work]
    assert (work_dir / TOKEN_FILE_NAME).exists()
    assert user_files_intact(personal)
    assert user_files_intact(work)
    assert app.runner.running_count == 0


def test_google_account_with_own_client_from_creation_to_removal(
    app: Application,
) -> None:
    profile = new_profile(app, ProviderType.GOOGLE_DRIVE, "Drive")
    other = new_profile(app, ProviderType.GOOGLE_DRIVE, "Other")
    client = OAuthClient(
        client_id="123-abc.apps.googleusercontent.com", client_secret="GOCSPX-s"
    )
    for each in (profile, other):
        app.accounts.save(each)
    app.rclone_configs.write(profile.id, settings_for(profile.account, client))

    for each in (profile, other):
        session = GoogleDriveAuthorization(
            each.account,
            runner=app.runner,
            config_store=app.rclone_configs,
            executable=app.rclone,
        )
        assert sign_in(session, None).signed_in

    # The token was stored next to the user's own client, not instead of it.
    assert app.rclone_configs.client(profile.id) == client
    assert app.rclone_configs.client(other.id) is None
    assert app.rclone_configs.refresh_token(profile.id) == "1//r"
    # Encrypted on disk, its password in the keyring.
    assert app.rclone_configs.is_encrypted(profile.id)
    password_key = CredentialKey(profile.id, CredentialKind.RCLONE_CONFIG_PASSWORD)
    assert app.keyring.get(password_key) is not None
    config_text = app.rclone_configs.config_file(profile.id).read_text()
    assert "GOCSPX" not in config_text
    assert "1//r" not in config_text
    accounts_text = app.accounts.path.read_text()
    assert "GOCSPX" not in accounts_text
    assert "refresh" not in accounts_text

    revoked: list[RevocationResult] = []
    app.disconnection.disconnect(profile, revoke_access=True, on_revoked=revoked.append)

    assert app.revocations == [(REVOKE_URL, {"token": "1//r"})]
    assert revoked[0].revoked
    assert not app.rclone_configs.config_file(profile.id).exists()
    assert app.keyring.get(password_key) is None
    assert app.rclone_configs.has_token(other.id)
    assert app.restart_repository().list_all() == [other]
    assert user_files_intact(profile)


def test_removal_can_be_repeated_after_an_interruption(app: Application) -> None:
    profile = new_profile(app, ProviderType.ONEDRIVE, "Personal")
    app.accounts.save(profile)
    session = OneDriveAuthorization(
        profile.account,
        runner=app.runner,
        config_store=app.onedrive_configs,
        executable=app.onedrive,
    )
    assert sign_in(session, f"{REDIRECT_URI}?code=ok").signed_in

    # As if the application stopped after the data was deleted but before
    # the profile was: the account is still listed and has no data left.
    app.onedrive_configs.remove(profile.id)
    assert app.restart_repository().list_all() == [profile]

    app.disconnection.disconnect(profile)
    assert app.restart_repository().list_all() == []
    assert user_files_intact(profile)


def test_account_files_never_leave_the_applications_folders(
    app: Application,
) -> None:
    profile = new_profile(app, ProviderType.GOOGLE_DRIVE, "Drive")
    app.accounts.save(profile)
    session = GoogleDriveAuthorization(
        profile.account,
        runner=app.runner,
        config_store=app.rclone_configs,
        executable=app.rclone,
    )
    assert sign_in(session, None).signed_in

    allowed = (app.root / "config", app.root / "state", app.root / "cache")
    sync_folder = profile.account.sync_target.local_path
    created = [
        path
        for path in app.root.rglob("*")
        if path.is_file() and path not in (app.onedrive, app.rclone)
    ]
    for path in created:
        assert path.is_relative_to(sync_folder) or any(
            path.is_relative_to(root) for root in allowed
        ), path
    assert sorted(p.name for p in sync_folder.rglob("*")) == ["Thesis", "chapter1.docx"]
    assert app.rclone_configs.refresh_token(profile.id) == "1//r"
