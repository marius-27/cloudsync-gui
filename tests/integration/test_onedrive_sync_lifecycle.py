"""A OneDrive account through every synchronization feature of stage 9.

Sign in, wait for the first two-way run to be confirmed (stage 12), then
synchronize it once, synchronize continuously with a local change,
refuse to change the direction while running, keep a second window out,
stop, change direction (confirmed) and interval, restart with the new
settings, and quit cleanly. Real processes, the real stores and a real Qt
timer are used; the client is a script that behaves like onedrive v2.5.12
and records, for every start, its arguments and the configuration it read.
"""

import json
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.accounts import (
    AccountStillSyncingError,
    AuthorizationResult,
    DirectionChange,
    DirectionChangeNotConfirmedError,
    IntervalChange,
)
from cloudsync_gui.application.errors import SyncAlreadyRunningError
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
from cloudsync_gui.infrastructure.providers.onedrive import (
    REDIRECT_URI,
    ClientDetection,
    OneDriveAuthorization,
    OneDriveConfigStore,
    OneDriveProvider,
    parse_config,
)
from cloudsync_gui.infrastructure.timers import Cancel, qt_schedule
from tests.integration.test_qt_process_runner import wait_until

SIMULATED_CLIENT = f"""#!{sys.executable}
import json, os, signal, sys, time
arguments = sys.argv[1:]
confdir = arguments[arguments.index("--confdir") + 1]
with open(os.path.join(confdir, "runs.jsonl"), "a") as log:
    config = open(os.path.join(confdir, "config")).read()
    log.write(json.dumps({{"arguments": arguments, "config": config}}) + "\\n")
if "--auth-files" in arguments:
    url_file, response_file = arguments[arguments.index("--auth-files") + 1].split(":")
    open(url_file, "w").write("https://login.microsoftonline.com/x")
    print("Waiting for --auth-files elements to be available.", flush=True)
    while not os.path.exists(response_file):
        time.sleep(0.02)
    os.remove(url_file)
    os.remove(response_file)
    open(os.path.join(confdir, "refresh_token"), "w").write("token")
    sys.exit(0)
def exit_request(*_):
    print("Aborting further file upload due to application exit request", flush=True)
    sys.exit(0)
signal.signal(signal.SIGTERM, exit_request)
# Like the client, which creates its database on its first run.
import sqlite3
database = sqlite3.connect(os.path.join(confdir, "items.sqlite3"))
database.execute("CREATE TABLE IF NOT EXISTS item (driveId TEXT, id TEXT)")
database.close()
print("Starting a sync with Microsoft OneDrive", flush=True)
print("Downloading file: Documents/report.docx ... done", flush=True)
print("Sync with Microsoft OneDrive is complete", flush=True)
if "--sync" in arguments:
    sys.exit(0)
time.sleep(0.3)
print("[M] Local file changed: Documents/notes.txt", flush=True)
print("Uploading modified file: Documents/notes.txt ... done", flush=True)
while True:
    time.sleep(0.05)
"""


def fast(seconds: float, callback: Callable[[], None]) -> Cancel:
    """The real Qt timer with the quiet period shortened for the test."""
    return qt_schedule(seconds / 100, callback)


@dataclass
class World:
    root: Path
    client: Path
    runner: QtProcessRunner
    accounts: TomlAccountRepository
    store: OneDriveConfigStore
    provider: OneDriveProvider
    sync: SyncService
    changes: list[SyncStatus]

    def runs(self, profile: AccountProfile) -> list[dict[str, object]]:
        path = self.store.config_dir(profile.id) / "runs.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()]

    def last_config(self, profile: AccountProfile) -> dict[str, str]:
        config = self.runs(profile)[-1]["config"]
        assert isinstance(config, str)
        return parse_config(config)

    def state(self, profile: AccountProfile) -> SyncState:
        return self.sync.status(profile.account).state


def make_provider(
    world_root: Path,
    runner: QtProcessRunner,
    client: Path,
    store: OneDriveConfigStore,
    changes: list[SyncStatus],
) -> OneDriveProvider:
    return OneDriveProvider(
        runner,
        store,
        detect=lambda: ClientDetection(
            info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
            executable=client,
        ),
        on_status_changed=changes.append,
        protected_folders=(world_root / "config",),
        schedule=fast,
        stop_grace_period=2,
        find_instances=list,
    )


@pytest.fixture
def world(qapp: QCoreApplication, tmp_path: Path) -> Iterator[World]:
    client = tmp_path / "onedrive"
    client.write_text(SIMULATED_CLIENT)
    client.chmod(0o755)
    runner = QtProcessRunner()
    store = OneDriveConfigStore(tmp_path / "config" / "onedrive")
    changes: list[SyncStatus] = []
    provider = make_provider(tmp_path, runner, client, store, changes)
    factory = ProviderFactory()
    factory.register(ProviderType.ONEDRIVE, lambda: provider)
    yield World(
        tmp_path,
        client,
        runner,
        TomlAccountRepository(tmp_path / "config" / "accounts.toml"),
        store,
        provider,
        SyncService(factory.get),
        changes,
    )
    runner.shutdown(grace_period=1)


@pytest.fixture
def profile(world: World) -> AccountProfile:
    folder = world.root / "OneDrive"
    folder.mkdir()
    (folder / "mine.txt").write_text("my own file")
    account = CloudAccount(
        id=new_account_id(ProviderType.ONEDRIVE),
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
    )
    # The user ticked "Start synchronizing when CloudSync GUI starts".
    created = AccountProfile(
        account=account, created_at=datetime.now(UTC), start_automatically=True
    )
    world.accounts.save(created)

    results: list[AuthorizationResult] = []
    urls: list[str] = []
    session = OneDriveAuthorization(
        created.account,
        runner=world.runner,
        config_store=world.store,
        executable=world.client,
        find_instances=list,
    )
    session.start(on_url=urls.append, on_finished=results.append)
    wait_until(lambda: bool(urls))
    session.submit_response(f"{REDIRECT_URI}?code=ok")
    wait_until(lambda: bool(results))
    assert results[0].signed_in
    return created


def test_the_whole_synchronization_lifecycle(
    world: World, profile: AccountProfile
) -> None:
    directions = DirectionChange(repository=world.accounts, status_of=world.sync.status)
    intervals = IntervalChange(repository=world.accounts)

    # 1. The first two-way run merges both sides: nothing runs, manually or
    #    continuously, until the user confirms it; then it runs once.
    for first in (world.sync.sync_now, world.sync.start):
        first(profile.account)
        status = world.sync.status(profile.account)
        assert status.reconciliation_required, status

    def syncs() -> int:
        return sum(
            "--sync" in arguments or "--monitor" in arguments
            for arguments in (run["arguments"] for run in world.runs(profile))
            if isinstance(arguments, list)
        )

    assert syncs() == 0  # only the sign-in ran the client
    world.sync.reconcile(profile.account, confirmed=True)
    wait_until(lambda: world.state(profile) is SyncState.STOPPED)
    first_sync = world.sync.status(profile.account).last_sync_at
    assert first_sync is not None
    manual = world.runs(profile)[-1]["arguments"]
    assert isinstance(manual, list)
    assert "--sync" in manual and "--monitor" not in manual
    assert world.last_config(profile)["bypass_data_preservation"] == "false"

    # 1b. Afterwards a manual synchronization simply runs.
    world.sync.sync_now(profile.account)
    wait_until(lambda: world.state(profile) is SyncState.STOPPED)
    assert syncs() == 2

    # 2. Continuous synchronization; a local change between cycles ends
    #    up to date again once it has been quiet.
    world.sync.start(profile.account)
    wait_until(lambda: sum(c.state is SyncState.IDLE for c in world.changes) >= 3)
    assert world.state(profile) is SyncState.IDLE
    assert world.last_config(profile)["monitor_log_frequency"] == "1"

    # 3. While it runs: no second run, no direction change, no second window.
    with pytest.raises(SyncAlreadyRunningError):
        world.sync.sync_now(profile.account)
    with pytest.raises(AccountStillSyncingError):
        directions.change(profile, SyncDirection.DOWNLOAD_ONLY, confirmed=True)
    other_runner = QtProcessRunner()
    try:
        other_window = make_provider(
            world.root, other_runner, world.client, world.store, []
        )
        other_window.start_sync(profile.account)
        assert "another CloudSync GUI window" in (
            other_window.get_status(profile.account).error_message or ""
        )
        assert other_runner.running_count == 0
    finally:
        other_runner.shutdown(grace_period=1)
    assert world.accounts.get(profile.id) == profile

    # 4. Stop cleanly.
    world.sync.stop(profile.account)
    wait_until(lambda: world.state(profile) is SyncState.STOPPED)
    assert world.runner.running_count == 0

    # 5. Change direction and interval; the risky way back needs confirming.
    downloading = directions.change(profile, SyncDirection.DOWNLOAD_ONLY)
    downloading = intervals.change(downloading, 900)
    with pytest.raises(DirectionChangeNotConfirmedError):
        directions.change(downloading, SyncDirection.BIDIRECTIONAL)
    reloaded = TomlAccountRepository(world.accounts.path).get(profile.id)
    assert reloaded == downloading

    # 6. Restarted, the client reads the new settings.
    world.sync.start(downloading.account)
    wait_until(lambda: world.state(downloading) is SyncState.IDLE)
    config = world.last_config(downloading)
    assert config["download_only"] == "true"
    assert "cleanup_local_files" not in config
    assert config["monitor_interval"] == "900"

    # 7. Quitting stops everything cleanly and leaves nothing running.
    assert world.sync.stop_all([downloading]) == [downloading]
    wait_until(lambda: not world.sync.active([downloading]))
    assert world.runner.running_count == 0
    assert world.state(downloading) is SyncState.STOPPED

    # The user's own files were never touched by any of this.
    assert (profile.account.sync_target.local_path / "mine.txt").read_text() == (
        "my own file"
    )
    # Every run used the account's own configuration directory.
    confdir = str(world.store.config_dir(profile.id))
    for run in world.runs(profile):
        arguments = run["arguments"]
        assert isinstance(arguments, list)
        assert arguments[:2] == ["--confdir", confdir]
        assert "--resync" not in arguments


def test_the_application_restarted_finds_the_account_as_it_was(
    world: World, profile: AccountProfile
) -> None:
    # An account used before: its first two-way run was confirmed then.
    world.sync.reconcile(profile.account, confirmed=True)
    wait_until(lambda: world.state(profile) is SyncState.STOPPED)
    IntervalChange(repository=world.accounts).change(profile, 1800)
    (again,) = TomlAccountRepository(world.accounts.path).list_all()
    assert again.account.sync_target.interval_seconds == 1800
    failures = world.sync.start_automatically([again])
    assert failures == {}
    wait_until(lambda: world.state(again) is SyncState.IDLE)
    assert world.last_config(again)["monitor_interval"] == "1800"
    world.sync.stop(again.account)
    wait_until(lambda: world.state(again) is SyncState.STOPPED)
