"""Two accounts of the same service never reach into each other (FR-02).

Each test has two accounts of one service, synchronized by the same
provider with real processes and a simulated engine (see the contract
suite). Their ids are chosen so that one is the beginning of the other
(``…-isolation`` and ``…-isolation2``): a comparison of paths or ids by
prefix would mistake one account's files or engine for the other's.
"""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.processes.inspection import (
    RunningProcess,
    list_processes,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    DriveScope,
    DriveSettings,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
)
from cloudsync_gui.infrastructure.providers.google_drive.interruptions import (
    mark_run_started,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfig,
    OneDriveConfigStore,
    OneDriveInstance,
    OneDriveProvider,
)
from cloudsync_gui.infrastructure.providers.onedrive.instances import config_dir_of
from tests.contracts.cloud_provider import simulated_engine
from tests.integration.test_provider_contracts import ONEDRIVE_LINES, RCLONE_LINES
from tests.integration.test_qt_process_runner import wait_until

PARTIAL = "big.bin.3bedfa7b.partial"  # an unfinished download of rclone v1.76.0


def as_engines(engine: Path) -> list[RunningProcess]:
    """The real process list, where the simulated ``engine`` script counts as
    the engine it stands for.

    A script runs as ``python <script> <arguments>``, so the system names the
    process after the interpreter; the providers look for the engine's own
    name. Everything else (the processes, their ids, their arguments) is
    what the system reports.
    """
    found = []
    for process in list_processes():
        arguments = process.arguments
        if len(arguments) > 1 and Path(arguments[1]) == engine:
            found.append(RunningProcess(process.pid, engine, arguments[1:]))
    return found


@dataclass
class Pair:
    """Two accounts of one service, and where each keeps its private data."""

    provider: CloudProvider
    first: CloudAccount
    second: CloudAccount
    state: Path
    private_dirs: Callable[[CloudAccount], list[Path]]
    """Every directory holding the account's sign-in, settings and state."""
    remove: Callable[[CloudAccount], None]
    """Delete the account's private data, as removing the account does."""
    runner: QtProcessRunner

    def behave(self, account: CloudAccount, mode: str) -> None:
        notes = self.state / account.id
        notes.mkdir(parents=True, exist_ok=True)
        (notes / "mode").write_text(mode)

    def events(self, account: CloudAccount) -> list[str]:
        events = self.state / account.id / "events"
        return events.read_text().splitlines() if events.exists() else []

    def arguments(self, account: CloudAccount) -> list[str]:
        log = self.state / account.id / "arguments"
        return log.read_text().splitlines() if log.exists() else []

    def status(self, account: CloudAccount) -> SyncStatus:
        return self.provider.get_status(account)

    def run(self, account: CloudAccount) -> SyncStatus:
        self.provider.sync_now(account)
        wait_until(lambda: not self.status(account).is_active, timeout_ms=10_000)
        return self.status(account)


def accounts(root: Path, provider: ProviderType) -> tuple[CloudAccount, CloudAccount]:
    made = []
    for suffix in ("", "2"):
        account_id = f"{provider.value}-isolation{suffix}"
        folder = root / "folders" / account_id
        folder.mkdir(parents=True)
        made.append(
            CloudAccount(
                id=AccountId(account_id),
                display_name=account_id,
                provider=provider,
                sync_target=SyncTarget(
                    local_path=folder,
                    remote_path=PurePosixPath("/"),
                    direction=SyncDirection.DOWNLOAD_ONLY,
                ),
            )
        )
    return made[0], made[1]


def onedrive_pair(root: Path) -> Pair:
    first, second = accounts(root, ProviderType.ONEDRIVE)
    client = simulated_engine(
        root / "bin" / "onedrive",
        root / "engine",
        runs=["--sync", "--monitor"],
        continuous=["--monitor"],
        lines=ONEDRIVE_LINES,
        accounts=[first.id, second.id],
    )
    store = OneDriveConfigStore(root / "config")
    for account in (first, second):
        store.write(account.id, OneDriveConfig.for_account(account))
        (store.config_dir(account.id) / TOKEN_FILE_NAME).write_text(account.id)
    detection = ClientDetection(
        info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
        executable=client,
    )
    runner = QtProcessRunner()
    return Pair(
        provider=OneDriveProvider(
            runner,
            store,
            detect=lambda: detection,
            protected_folders=[root / "config"],
            find_instances=lambda: [
                OneDriveInstance(p.pid, config_dir_of(p.arguments))
                for p in as_engines(client)
            ],
        ),
        first=first,
        second=second,
        state=root / "engine",
        private_dirs=lambda account: [store.config_dir(account.id)],
        remove=lambda account: store.remove(account.id),
        runner=runner,
    )


def google_pair(root: Path) -> Pair:
    first, second = accounts(root, ProviderType.GOOGLE_DRIVE)
    rclone = simulated_engine(
        root / "bin" / "rclone",
        root / "engine",
        runs=["copy", "sync", "bisync"],
        continuous=[],
        lines=RCLONE_LINES,
        stream="stderr",
        accounts=[first.id, second.id],
    )
    store = RcloneConfigStore(root / "config", root / "state", root / "cache")
    for account in (first, second):
        config = store.write(account.id, DriveSettings(scope=DriveScope.READ_ONLY))
        config.write_text(
            config.read_text().rstrip()
            + f'\ntoken = {{"access_token": "x", "refresh_token": "{account.id}"}}\n'
        )
    detection = RcloneDetection(
        info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
        executable=rclone,
    )
    runner = QtProcessRunner()
    return Pair(
        provider=GoogleDriveProvider(
            runner,
            store,
            detect=lambda: detection,
            backup_root=root / "backups",
            protected_folders=[root / "config", root / "state", root / "cache"],
            find_processes=lambda: as_engines(rclone),
        ),
        first=first,
        second=second,
        state=root / "engine",
        private_dirs=lambda account: [
            store.config_file(account.id).parent,
            store.cache_dir(account.id),
            store.workdir(account.id).parent,
        ],
        remove=lambda account: store.remove(account.id),
        runner=runner,
    )


@pytest.fixture(params=["onedrive", "google_drive"])
def pair(
    request: pytest.FixtureRequest, qapp: QCoreApplication, tmp_path: Path
) -> Iterator[Pair]:
    made = (onedrive_pair if request.param == "onedrive" else google_pair)(tmp_path)
    yield made
    for account in (made.first, made.second):
        made.provider.stop_sync(account)
    made.runner.shutdown(grace_period=2)


def test_their_private_data_never_overlaps(pair: Pair) -> None:
    for mine in pair.private_dirs(pair.first):
        for theirs in pair.private_dirs(pair.second):
            assert not mine.is_relative_to(theirs)
            assert not theirs.is_relative_to(mine)


def test_both_run_at_once_each_with_its_own_settings(pair: Pair) -> None:
    # The longer id first: a check by prefix then takes the second account's
    # running engine for the first's own.
    for account in (pair.second, pair.first):
        pair.behave(account, "slow")
        pair.provider.sync_now(account)
    wait_until(
        lambda: bool(pair.events(pair.first) and pair.events(pair.second)),
        timeout_ms=10_000,
    )

    # Neither run was taken for the other's engine left running.
    for account in (pair.first, pair.second):
        assert pair.status(account).is_active, pair.status(account).error_message
    # Each engine was given its own account's files, and nothing of the other's
    # (compared by whole path components: one id begins the other).
    for account, other in ((pair.first, pair.second), (pair.second, pair.first)):
        (line,) = pair.arguments(account)
        paths = [Path(arg) for arg in json.loads(line) if arg.startswith("/")]
        names = {name for path in paths for name in path.parts}
        assert account.id in names
        assert other.id not in names
        other_folder = other.sync_target.local_path
        assert not any(path.is_relative_to(other_folder) for path in paths)


@pytest.mark.parametrize("stopped", ["first", "second"])
def test_stopping_one_leaves_the_other_running(pair: Pair, stopped: str) -> None:
    # The longer id first: a check by prefix then takes the second account's
    # running engine for the first's own.
    for account in (pair.second, pair.first):
        pair.behave(account, "slow")
        pair.provider.sync_now(account)
    wait_until(
        lambda: bool(pair.events(pair.first) and pair.events(pair.second)),
        timeout_ms=10_000,
    )

    one, other = (
        (pair.first, pair.second) if stopped == "first" else (pair.second, pair.first)
    )
    pair.provider.stop_sync(one)
    wait_until(lambda: not pair.status(one).is_active, timeout_ms=10_000)

    assert pair.events(one)[-1] == "stopped"
    assert "stopped" not in pair.events(other)
    assert pair.status(other).is_active


@pytest.mark.parametrize("mode", ["fail", "auth", "offline"])
def test_a_failure_of_one_is_not_the_others(pair: Pair, mode: str) -> None:
    pair.behave(pair.first, mode)
    pair.behave(pair.second, "ok")

    failed, fine = pair.run(pair.first), pair.run(pair.second)

    assert failed.state is SyncState.ERROR
    assert fine.state is SyncState.STOPPED, fine.error_message
    assert fine.last_sync_at is not None
    assert not (fine.sign_in_required or fine.offline)
    # And the other way round: the next good run of the first clears only its own.
    pair.behave(pair.first, "ok")
    assert pair.run(pair.first).state is SyncState.STOPPED
    assert pair.status(pair.second) == fine


def test_removing_one_keeps_the_others_sign_in(pair: Pair) -> None:
    pair.run(pair.first)
    pair.run(pair.second)
    kept = {path: sorted(path.rglob("*")) for path in pair.private_dirs(pair.second)}

    pair.remove(pair.first)

    assert not any(path.exists() for path in pair.private_dirs(pair.first))
    for path, contents in kept.items():
        assert sorted(path.rglob("*")) == contents
    assert pair.run(pair.second).state is SyncState.STOPPED
    assert pair.first.sync_target.local_path.exists()  # files are never touched


def test_an_interrupted_run_is_cleaned_up_only_in_its_own_folder(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    """Unfinished downloads are moved aside after a killed rclone run; only
    from the folder of the account whose run it was."""
    pair = google_pair(tmp_path)
    try:
        store_dir = pair.private_dirs(pair.first)[0]
        mark_run_started(store_dir, pair.first.sync_target.local_path)
        for account in (pair.first, pair.second):
            (account.sync_target.local_path / PARTIAL).write_text(account.id)

        assert pair.run(pair.second).state is SyncState.STOPPED
        for account in (pair.first, pair.second):
            assert (account.sync_target.local_path / PARTIAL).exists()

        status = pair.run(pair.first)
        assert status.state is SyncState.STOPPED, status.error_message
        assert not (pair.first.sync_target.local_path / PARTIAL).exists()
        assert (pair.second.sync_target.local_path / PARTIAL).read_text() == (
            pair.second.id
        )
        (moved,) = (tmp_path / "backups").rglob(PARTIAL)
        assert moved.read_text() == pair.first.id
    finally:
        pair.runner.shutdown(grace_period=2)
