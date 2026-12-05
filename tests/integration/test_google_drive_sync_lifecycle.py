"""A Google Drive account through every synchronization feature of stage 10.

Sign in, download, switch to uploading (a new sign-in for the wider access),
switch to two-way, refuse the first full comparison until it is confirmed,
merge, synchronize changes and deletions both ways, refuse changes while a
run is going, restart the application, sign in anew (which asks for a new
comparison) and disconnect.

Real processes, the real stores and the real rclone engine are used. A
wrapper stands in for the rclone executable: ``rclone authorize`` prints a
token as the real one does after a browser sign-in, and every other command
runs the real rclone with the account's ``gdrive`` remote swapped for a
local folder that plays the part of Google Drive. Each command line is
recorded, so the test can also check what was never run.
"""

import json
import shutil
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.accounts import (
    AccountDisconnection,
    AccountStillSyncingError,
    AuthorizationResult,
    DirectionChange,
)
from cloudsync_gui.application.errors import (
    ReconciliationNotConfirmedError,
    SyncAlreadyRunningError,
)
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
    new_account_id,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleDriveAccountCleanup,
    GoogleDriveAuthorization,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
)
from cloudsync_gui.infrastructure.providers.google_drive.bisync import ACCESS_CHECK_FILE
from tests.fakes import InMemoryCredentialStore
from tests.integration.test_qt_process_runner import wait_until

REAL_RCLONE = shutil.which("rclone")

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")

WRAPPER = """#!{python}
import json, os, sys
arguments = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(arguments) + "\\n")
if "authorize" in arguments:
    counter = {counter!r}
    number = int(open(counter).read()) + 1 if os.path.exists(counter) else 1
    open(counter, "w").write(str(number))
    print("NOTICE: Please go to the following link: "
          "http://127.0.0.1:53682/auth?state=abc", file=sys.stderr, flush=True)
    print("Paste the following into your remote machine --->")
    print(json.dumps({{"access_token": "a", "refresh_token": f"1//sign-in-{{number}}",
                      "expiry": "2099-01-01T00:00:00Z"}}))
    print("<---End paste")
    sys.exit(0)
index = arguments.index("--config")
arguments[index + 1] = {local_config!r}
extra = {extra!r}
if os.path.exists(extra):
    arguments += open(extra).read().split()
os.execv({rclone!r}, [{rclone!r}, *arguments])
"""


@dataclass
class Application:
    """What main.py wires together for Google Drive, in a temporary folder."""

    root: Path
    rclone: Path
    runner: QtProcessRunner
    accounts: TomlAccountRepository
    configs: RcloneConfigStore
    sync: SyncService
    directions: DirectionChange
    disconnection: AccountDisconnection
    online: Path
    backups: Path
    extra: Path
    keyring: InMemoryCredentialStore

    def commands(self) -> list[list[str]]:
        log = self.root / "commands.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()]


def wire(
    root: Path,
    runner: QtProcessRunner,
    rclone: Path,
    keyring: InMemoryCredentialStore,
) -> Application:
    """Build the application's objects; called again to simulate a restart."""
    accounts = TomlAccountRepository(root / "config" / "accounts.toml")
    configs = RcloneConfigStore(
        root / "config" / "rclone",
        root / "state",
        root / "cache",
        credentials=keyring,
    )
    factory = ProviderFactory()
    factory.register(
        ProviderType.GOOGLE_DRIVE,
        lambda: GoogleDriveProvider(
            runner,
            configs,
            detect=lambda: RcloneDetection(
                info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
                executable=rclone,
            ),
            backup_root=root / "data" / "backups",
            protected_folders=[root / "config", root / "state", root / "data"],
            find_processes=list,
        ),
    )
    sync = SyncService(factory.get)
    return Application(
        root=root,
        rclone=rclone,
        runner=runner,
        accounts=accounts,
        configs=configs,
        sync=sync,
        directions=DirectionChange(repository=accounts, status_of=sync.status),
        disconnection=AccountDisconnection(
            repository=accounts,
            status_of=sync.status,
            cleanups={ProviderType.GOOGLE_DRIVE: GoogleDriveAccountCleanup(configs)},
            revokers={},
            credentials=keyring,
        ),
        online=root / "online",
        backups=root / "data" / "backups",
        extra=root / "extra-arguments",
        keyring=keyring,
    )


@pytest.fixture
def app(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Application]:
    assert REAL_RCLONE is not None
    local_remote = tmp_path / "local-remote.conf"
    local_remote.write_text("[gdrive]\ntype = local\n")
    rclone = tmp_path / "rclone"
    rclone.write_text(
        WRAPPER.format(
            python=sys.executable,
            log=str(tmp_path / "commands.jsonl"),
            counter=str(tmp_path / "sign-ins"),
            local_config=str(local_remote),
            extra=str(tmp_path / "extra-arguments"),
            rclone=REAL_RCLONE,
        )
    )
    rclone.chmod(0o755)
    runner = QtProcessRunner()
    application = wire(tmp_path, runner, rclone, InMemoryCredentialStore())
    yield application
    runner.shutdown(grace_period=1)


def sign_in(app: Application, profile: AccountProfile, *, renew: bool = False) -> None:
    session = GoogleDriveAuthorization(
        profile.account,
        runner=app.runner,
        config_store=app.configs,
        executable=app.rclone,
        renew=renew,
    )
    results: list[AuthorizationResult] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    wait_until(lambda: bool(results))
    assert results[0].signed_in, results[0]


def run_once(app: Application, profile: AccountProfile) -> SyncStatus:
    app.sync.sync_now(profile.account)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    return app.sync.status(profile.account)


def change_direction(
    app: Application, profile: AccountProfile, direction: SyncDirection
) -> AccountProfile:
    return app.directions.change(profile, direction, confirmed=True)


def files(folder: Path) -> dict[str, str]:
    """The user's files in ``folder`` (the two-way check file left out)."""
    return {
        path.relative_to(folder).as_posix(): path.read_text()
        for path in sorted(folder.rglob("*"))
        if path.is_file() and path.name != ACCESS_CHECK_FILE
    }


def test_google_drive_account_through_every_synchronization_feature(
    app: Application,
) -> None:
    local = app.root / "home" / "Google Drive"
    (local / "Thesis").mkdir(parents=True)
    (local / "Thesis" / "chapter1.txt").write_text("my chapter")
    (app.online / "Shared").mkdir(parents=True)
    (app.online / "Shared" / "report.txt").write_text("team report")
    profile = AccountProfile(
        account=CloudAccount(
            id=new_account_id(ProviderType.GOOGLE_DRIVE),
            display_name="University",
            provider=ProviderType.GOOGLE_DRIVE,
            sync_target=SyncTarget(
                local_path=local,
                remote_path=PurePosixPath(app.online.as_posix()),
                direction=SyncDirection.DOWNLOAD_ONLY,
            ),
        ),
        created_at=datetime.now(UTC),
    )
    app.accounts.save(profile)

    # 1. Download-only: Drive's files arrive, nothing goes up.
    sign_in(app, profile)
    status = run_once(app, profile)
    assert status.state is SyncState.STOPPED, status.error_message
    assert files(local) == {
        "Shared/report.txt": "team report",
        "Thesis/chapter1.txt": "my chapter",
    }
    assert files(app.online) == {"Shared/report.txt": "team report"}

    # 2. Upload-only needs wider access than the read-only sign-in: the old
    #    token is dropped and nothing runs until the user signs in again.
    profile = change_direction(app, profile, SyncDirection.UPLOAD_ONLY)
    assert run_once(app, profile).sign_in_required
    sign_in(app, profile)
    status = run_once(app, profile)
    assert status.state is SyncState.STOPPED, status.error_message
    assert files(app.online) == {
        "Shared/report.txt": "team report",
        "Thesis/chapter1.txt": "my chapter",
    }

    # 3. Two-way: nothing runs before the full comparison is confirmed.
    profile = change_direction(app, profile, SyncDirection.BIDIRECTIONAL)
    (local / "draft.txt").write_text("local draft")
    (app.online / "online-notes.txt").write_text("online notes")
    status = run_once(app, profile)
    assert status.reconciliation_required
    assert not (app.online / "draft.txt").exists()
    with pytest.raises(ReconciliationNotConfirmedError):
        app.sync.reconcile(profile.account)
    app.sync.reconcile(profile.account, confirmed=True)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    status = app.sync.status(profile.account)
    assert status.state is SyncState.STOPPED, status.error_message
    assert files(local) == files(app.online)
    assert "draft.txt" in files(app.online)
    assert "online-notes.txt" in files(local)

    # 4. Regular runs: changes and deletions travel both ways.
    (local / "draft.txt").unlink()
    (app.online / "online-notes.txt").write_text("online notes, edited")
    status = run_once(app, profile)
    assert status.state is SyncState.STOPPED, status.error_message
    assert "draft.txt" not in files(app.online)
    assert files(local)["online-notes.txt"] == "online notes, edited"
    assert files(local) == files(app.online)

    # 5. While a run is going nothing else may touch the account.
    (local / "video.bin").write_bytes(b"v" * (4 * 1024 * 1024))
    app.extra.write_text("--bwlimit 2M")
    app.sync.sync_now(profile.account)
    with pytest.raises(SyncAlreadyRunningError):
        app.sync.sync_now(profile.account)
    with pytest.raises(AccountStillSyncingError):
        app.directions.change(profile, SyncDirection.DOWNLOAD_ONLY, confirmed=True)
    with pytest.raises(AccountStillSyncingError):
        app.disconnection.disconnect(profile)
    wait_until(lambda: not app.sync.status(profile.account).is_active, 30_000)
    assert app.sync.status(profile.account).state is SyncState.STOPPED
    app.extra.unlink()

    # 6. After a restart the saved state is used: no new comparison.
    # The keyring outlives the application, like the system's Secret Service.
    restarted = wire(app.root, app.runner, app.rclone, app.keyring)
    profile = restarted.accounts.get(profile.id) or profile
    (app.online / "after-restart.txt").write_text("hello again")
    status = run_once(restarted, profile)
    assert status.state is SyncState.STOPPED, status.error_message
    assert files(local)["after-restart.txt"] == "hello again"

    # 7. A new sign-in may be another Google user: compare everything again.
    # ("Sign in again" in the window renews even a working sign-in.)
    sign_in(restarted, profile, renew=True)
    assert restarted.configs.refresh_token(profile.id) == "1//sign-in-3"
    assert run_once(restarted, profile).reconciliation_required

    # 8. Disconnecting removes the application's data, never the user's.
    restarted.disconnection.disconnect(profile)
    assert restarted.accounts.list_all() == []
    assert not restarted.configs.config_file(profile.id).exists()
    assert not restarted.configs.workdir(profile.id).exists()
    assert files(local)["Thesis/chapter1.txt"] == "my chapter"
    assert files(app.online)["Thesis/chapter1.txt"] == "my chapter"
    assert app.runner.running_count == 0

    # What ran, and what never did.
    commands = app.commands()
    transfers = [c for c in commands if {"copy", "bisync"} & set(c)]
    assert all(c[c.index("--config") + 1].endswith("rclone.conf") for c in transfers)
    assert not any("--force" in c for c in commands)
    resyncs = [c for c in commands if "--resync" in c]
    assert len(resyncs) == 1  # only the confirmed one
    workdir = str(app.configs.workdir(profile.id))
    for command in (c for c in commands if "bisync" in c):
        assert command[command.index("--workdir") + 1] == workdir
    assert not any("sync" in c for c in transfers)  # the mirroring command
