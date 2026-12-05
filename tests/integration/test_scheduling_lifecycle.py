"""Google Drive accounts kept in sync by themselves: every feature of stage 11.

Accounts start with the application and take turns (at most two runs at
once), a saved file is sent after a quiet moment, a burst of files in one
run, a file saved during a run right after it, download-only accounts are
not watched but follow the cloud at their interval, a two-way account's
own downloads start no further run, failed runs are retried sooner and
sooner, a run blocked by an account sharing its files starts as soon as
that one ends, and quitting leaves nothing running.

As in stage 10, real processes and the real rclone engine are used, with
a local folder playing the part of Google Drive. Time is compressed for the
timers only (one second of the application's time is 10 ms): the clock
stays real, so the quiet moment after each run lasts its real 2 s.
"""

import json
import sys
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.scheduling import PeriodicScheduler
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    DEFAULT_RUN_ECHO,
    MAX_PARALLEL_RUNS,
    AccountId,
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
from cloudsync_gui.infrastructure.locations import folders_overlap
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleDriveAuthorization,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
)
from cloudsync_gui.infrastructure.timers import Cancel, qt_schedule
from cloudsync_gui.infrastructure.watching import WatchdogChangeMonitor
from tests.fakes import InMemoryCredentialStore
from tests.integration.test_google_drive_sync_lifecycle import (
    REAL_RCLONE,
    WRAPPER,
    files,
)
from tests.integration.test_qt_process_runner import wait_until

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")

TIME_SCALE = 0.01
"""Real seconds per second of the application's timers."""


def compressed(seconds: float, callback: Callable[[], None]) -> Cancel:
    return qt_schedule(seconds * TIME_SCALE, callback)


@dataclass
class Application:
    """What main.py wires together for scheduled Google Drive accounts."""

    root: Path
    rclone: Path
    runner: QtProcessRunner
    accounts: TomlAccountRepository
    configs: RcloneConfigStore
    sync: SyncService
    scheduler: PeriodicScheduler
    monitor: WatchdogChangeMonitor
    online: Path
    extra: Path
    run_ends: dict[AccountId, list[float]]
    """When each account's runs ended (time.monotonic())."""
    run_starts: dict[AccountId, list[float]]

    def runs_of(self, profile: AccountProfile) -> int:
        """How many engine runs the account had (from the command log)."""
        log = self.root / "commands.jsonl"
        if not log.exists():
            return 0
        config = str(self.configs.config_file(profile.id))
        return sum(
            1
            for line in log.read_text().splitlines()
            if config in json.loads(line) and "authorize" not in json.loads(line)
        )

    def running(self, *profiles: AccountProfile) -> list[str]:
        return [
            p.display_name for p in profiles if self.sync.status(p.account).is_active
        ]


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
    accounts = TomlAccountRepository(tmp_path / "config" / "accounts.toml")
    configs = RcloneConfigStore(
        tmp_path / "config" / "rclone",
        tmp_path / "state",
        tmp_path / "cache",
        credentials=InMemoryCredentialStore(),
    )
    listeners: list[Callable[[SyncStatus], None]] = []
    run_ends: dict[AccountId, list[float]] = {}
    run_starts: dict[AccountId, list[float]] = {}
    active: set[AccountId] = set()

    def status_changed(status: SyncStatus) -> None:
        if status.is_active and status.account_id not in active:
            active.add(status.account_id)
            run_starts.setdefault(status.account_id, []).append(time.monotonic())
        elif not status.is_active and status.account_id in active:
            active.discard(status.account_id)
            run_ends.setdefault(status.account_id, []).append(time.monotonic())
        for listener in listeners:
            listener(status)

    factory = ProviderFactory()
    factory.register(
        ProviderType.GOOGLE_DRIVE,
        lambda: GoogleDriveProvider(
            runner,
            configs,
            on_status_changed=status_changed,
            detect=lambda: RcloneDetection(
                info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
                executable=rclone,
            ),
            backup_root=tmp_path / "data" / "backups",
            protected_folders=[tmp_path / "config", tmp_path / "state"],
            find_processes=list,
        ),
    )

    def saved(account_id: AccountId) -> CloudAccount | None:
        profile = accounts.get(account_id)
        return profile.account if profile is not None else None

    sync = SyncService(
        factory.get,
        accounts=lambda: [p.account for p in accounts.list_all()],
        folders_overlap=folders_overlap,
    )
    monitor = WatchdogChangeMonitor(
        lambda account_id, by_user: scheduler.on_local_change(account_id, by_user)
    )
    scheduler = PeriodicScheduler(
        sync,
        saved,
        schedule=compressed,
        clock=lambda: datetime.now(UTC),
        watcher=monitor,
        max_parallel=MAX_PARALLEL_RUNS,
    )
    listeners.append(scheduler.on_status)
    yield Application(
        root=tmp_path,
        rclone=rclone,
        runner=runner,
        accounts=accounts,
        configs=configs,
        sync=sync,
        scheduler=scheduler,
        monitor=monitor,
        online=tmp_path / "online",
        extra=tmp_path / "extra-arguments",
        run_ends=run_ends,
        run_starts=run_starts,
    )
    scheduler.disable_all()
    monitor.shutdown()
    runner.shutdown(grace_period=1)


def add_account(
    app: Application,
    name: str,
    direction: SyncDirection,
    *,
    local: Path | None = None,
    interval: int = 3600,
) -> AccountProfile:
    """A saved, signed-in account with its own local and online folders."""
    local = local or app.root / "home" / name
    local.mkdir(parents=True, exist_ok=True)
    online = app.online / name
    online.mkdir(parents=True, exist_ok=True)
    profile = AccountProfile(
        account=CloudAccount(
            id=new_account_id(ProviderType.GOOGLE_DRIVE),
            display_name=name,
            provider=ProviderType.GOOGLE_DRIVE,
            sync_target=SyncTarget(
                local_path=local,
                remote_path=PurePosixPath(online.as_posix()),
                direction=direction,
                interval_seconds=interval,
            ),
        ),
        created_at=datetime.now(UTC),
        start_automatically=True,
    )
    app.accounts.save(profile)
    session = GoogleDriveAuthorization(
        profile.account,
        runner=app.runner,
        config_store=app.configs,
        executable=app.rclone,
    )
    results: list[object] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    wait_until(lambda: bool(results))
    return profile


def arrived(folder: Path) -> set[str]:
    """Names of the files completely there, safe to call during a transfer
    (rclone's ``.partial`` files come and go meanwhile)."""
    names: set[str] = set()
    for path in folder.rglob("*"):
        if path.name.endswith(".partial"):
            continue
        try:
            if path.is_file():
                names.add(path.relative_to(folder).as_posix())
        except OSError:
            continue
    return names


def idle(app: Application, *profiles: AccountProfile) -> None:
    wait_until(lambda: not app.running(*profiles), 30_000)


def past_the_echo(app: Application, profile: AccountProfile) -> None:
    """Wait until changes no longer count as the engine's own writes."""
    ended = app.run_ends[profile.id][-1]
    wait_until(lambda: time.monotonic() - ended > DEFAULT_RUN_ECHO + 0.2, 10_000)


def stays(condition: Callable[[], bool], seconds: float) -> bool:
    """Whether ``condition`` holds during the whole period."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not condition():
            return False
        wait_until(lambda: True)
        time.sleep(0.02)
    return condition()


def test_accounts_kept_in_sync_by_the_scheduler(app: Application) -> None:
    work = add_account(app, "Work", SyncDirection.UPLOAD_ONLY)
    home = add_account(app, "Home", SyncDirection.UPLOAD_ONLY)
    photos = add_account(app, "Photos", SyncDirection.DOWNLOAD_ONLY, interval=300)
    (work.account.sync_target.local_path / "plan.txt").write_text("plan")
    (app.online / "Photos" / "beach.jpg").write_text("beach")
    everyone = (work, home, photos)

    # 1. Started with the application: two runs at once, the third waits.
    app.extra.write_text("--bwlimit 1M")  # long enough to see the turns
    (home.account.sync_target.local_path / "big.bin").write_bytes(b"h" * 400_000)
    for profile in everyone:
        app.scheduler.enable(profile.account, wait_turn=True)
    wait_until(lambda: len(app.running(*everyone)) == 2)
    assert app.running(*everyone) == ["Work", "Home"]
    assert app.scheduler.is_waiting_turn(photos.id)
    app.extra.unlink()
    wait_until(lambda: app.runs_of(photos) == 1, 30_000)
    idle(app, *everyone)
    assert files(app.online / "Work") == {"plan.txt": "plan"}
    assert files(photos.account.sync_target.local_path) == {"beach.jpg": "beach"}
    assert app.monitor.watching() == [work.id, home.id]  # not download-only

    # 2. A saved file is sent after a quiet moment, long before the hour.
    past_the_echo(app, work)
    runs = app.runs_of(work)
    (work.account.sync_target.local_path / "letter.txt").write_text("dear")
    wait_until(lambda: "letter.txt" in arrived(app.online / "Work"), 10_000)
    assert app.runs_of(work) == runs + 1

    # 3. A burst of files, longer than the quiet moment (15 s, 0.15 s here)
    #    but never pausing that long, goes in one run once it is over.
    idle(app, work)
    past_the_echo(app, work)
    runs = app.runs_of(work)
    folder = work.account.sync_target.local_path / "Scans"
    folder.mkdir()
    for number in range(25):  # ~0.4 s
        (folder / f"scan-{number}.pdf").write_text(f"scan {number}")
        wait_until(lambda: True)  # let the scheduler see each change
        time.sleep(0.015)
    wait_until(lambda: len(arrived(app.online / "Work")) == 27, 10_000)
    idle(app, work)
    assert stays(lambda: app.runs_of(work) == runs + 1, 1.0)

    # 3b. A file saved while a long upload runs (which listed the folder
    #     already) is sent right after it, not at the hour (36 s here).
    past_the_echo(app, work)
    (work.account.sync_target.local_path / "video.bin").write_bytes(b"v" * 3_000_000)
    app.extra.write_text("--bwlimit 1M")
    wait_until(lambda: app.running(work) == ["Work"], 10_000)
    app.extra.unlink()
    wait_until(lambda: True)
    time.sleep(0.5)  # the run has listed the folder by now
    (work.account.sync_target.local_path / "saved-meanwhile.txt").write_text("s")
    wait_until(lambda: "saved-meanwhile.txt" in arrived(app.online / "Work"), 20_000)
    idle(app, work)
    follow_up = app.run_starts[work.id][-1] - app.run_ends[work.id][-2]
    assert 0 <= follow_up < 5  # soon after it, not at the hour (36 s here)

    # 4. Download-only follows the cloud at its interval (5 min, 3 s here),
    #    by itself, and a local change starts no run.
    photos_folder = photos.account.sync_target.local_path
    (app.online / "Photos" / "mountain.jpg").write_text("mountain")
    wait_until(lambda: "mountain.jpg" in arrived(photos_folder), 10_000)
    idle(app, photos)
    past_the_echo(app, photos)
    runs = app.runs_of(photos)
    (photos_folder / "local-only.txt").write_text("x")
    # Well past the quiet moment (0.15 s here), before the next interval.
    assert stays(lambda: app.runs_of(photos) == runs, 0.5)
    app.scheduler.disable(photos.id)
    idle(app, photos)
    assert "local-only.txt" not in arrived(app.online / "Photos")

    # 4b. Two-way: the first full comparison waits for the user; afterwards
    #     the engine's own downloads start no further run, a user's edit does.
    shared = add_account(app, "Shared", SyncDirection.BIDIRECTIONAL)
    shared_folder = shared.account.sync_target.local_path
    (app.online / "Shared" / "agenda.txt").write_text("agenda")
    app.scheduler.enable(shared.account)
    idle(app, shared)
    assert app.scheduler.is_waiting_for_user(shared.id)
    app.sync.reconcile(shared.account, confirmed=True)
    idle(app, shared)
    assert files(shared_folder) == {"agenda.txt": "agenda"}

    (app.online / "Shared" / "budget.txt").write_text("budget")
    (app.online / "Shared" / "Year").mkdir()
    (app.online / "Shared" / "Year" / "plan.txt").write_text("year plan")
    runs = app.runs_of(shared)
    app.sync.sync_now(shared.account)  # downloads into the watched folder
    idle(app, shared)
    assert "Year/plan.txt" in arrived(shared_folder)
    assert stays(lambda: app.runs_of(shared) == runs + 1, 1.0)

    past_the_echo(app, shared)
    (shared_folder / "agenda.txt").write_text("agenda, edited")
    wait_until(lambda: app.runs_of(shared) == runs + 2, 10_000)
    idle(app, shared)
    assert files(app.online / "Shared")["agenda.txt"] == "agenda, edited"
    app.scheduler.disable(shared.id)

    # 5. Failed runs are retried sooner and sooner, then the interval is back.
    past_the_echo(app, work)
    app.extra.write_text("--no-such-flag")
    (work.account.sync_target.local_path / "retry.txt").write_text("retry")
    wait_until(lambda: app.scheduler.failures(work.id) >= 3, 20_000)
    # From the end of a failed run to the start of its retry: 60 s, then
    # 120 s (0.6 s and 1.2 s here); a busy machine delays both alike.
    ends, starts = app.run_ends[work.id][-3:-1], app.run_starts[work.id][-2:]
    waits = [start - end for end, start in zip(ends, starts, strict=True)]
    assert waits[1] - waits[0] > 0.6 * 0.5
    app.extra.unlink()
    wait_until(lambda: "retry.txt" in arrived(app.online / "Work"), 20_000)
    idle(app, work)
    assert app.scheduler.failures(work.id) == 0
    assert app.sync.status(work.account).state is SyncState.STOPPED

    # 6. An account inside Work's folder runs (the user's "Sync Now"):
    #    Work's due run waits for it, then starts at once.
    team = add_account(
        app,
        "Team",
        SyncDirection.UPLOAD_ONLY,
        local=work.account.sync_target.local_path / "Team",
    )
    # Big enough to outlast rclone's initial burst under the limit (~3 s).
    (team.account.sync_target.local_path / "slides.bin").write_bytes(b"t" * 3_000_000)
    app.extra.write_text("--bwlimit 1M")
    app.sync.sync_now(team.account)
    wait_until(lambda: app.runs_of(team) == 1)
    app.extra.unlink()
    past_the_echo(app, work)
    assert app.running(work, team) == ["Team"]
    (work.account.sync_target.local_path / "minutes.txt").write_text("minutes")
    wait_until(lambda: app.scheduler.is_waiting_turn(work.id), 10_000)
    assert app.running(work, team) == ["Team"]
    wait_until(lambda: "minutes.txt" in arrived(app.online / "Work"), 20_000)
    idle(app, work, team)  # the file arrives before the run has ended
    waited = app.run_starts[work.id][-1] - app.run_ends[team.id][-1]
    # Work started as soon as Team ended: not at its next retry (1 min after
    # each refusal, 0.6 s here) nor at the hour (36 s here).
    assert 0 <= waited < 0.3

    # 7. Quitting: nothing planned, nothing watched, nothing running.
    before = set(threading.enumerate())
    app.scheduler.disable_all()
    app.sync.stop_all(app.accounts.list_all())
    app.monitor.shutdown()
    idle(app, work, home, team)
    assert app.scheduler.scheduled() == []
    assert app.monitor.watching() == []
    assert app.runner.running_count == 0
    assert not [t for t in set(threading.enumerate()) - before if t.is_alive()]
