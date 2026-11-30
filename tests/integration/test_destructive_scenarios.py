"""What could delete the user's files, end to end with the real rclone.

The application's protections are wired as in ``main.py`` (folder checks,
the emptied-folder guard, the deletion limit, the check file and the
settings backups), and each scenario shows the layers that stop it before
anything is lost, and where a file that is deleted can be found again.
A local folder plays the part of Google Drive.
"""

import sys
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.accounts import (
    AccountDisconnection,
    DirectionChange,
)
from cloudsync_gui.application.errors import EmptyFolderError, LocalFolderError
from cloudsync_gui.application.safety import EmptyFolderGuard
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    EngineInfo,
    FolderRules,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
    needs_confirmation,
    new_account_id,
)
from cloudsync_gui.infrastructure.folders import check_sync_folder, holds_files
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.persistence.config_backups import (
    ConfigBackupStore,
)
from cloudsync_gui.infrastructure.persistence.folder_history import (
    JsonFolderHistory,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleDriveAccountCleanup,
    GoogleDriveProvider,
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    ACCESS_CHECK_FILE,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RcloneDetection,
)
from tests.fakes import InMemoryCredentialStore
from tests.integration.test_google_drive_sync_lifecycle import (
    REAL_RCLONE,
    WRAPPER,
    Application,
    files,
    sign_in,
)
from tests.integration.test_qt_process_runner import wait_until

pytestmark = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")


@dataclass
class Guarded:
    """The application with every protection of ``main.py`` in place."""

    app: Application
    guard: EmptyFolderGuard
    backups: ConfigBackupStore

    @property
    def sync(self) -> SyncService:
        return self.app.sync

    def runs(self) -> int:
        """How many rclone commands have run so far."""
        log = self.app.root / "commands.jsonl"
        return len(log.read_text().splitlines()) if log.exists() else 0

    def backup_reasons(self) -> list[str]:
        return [backup.reason for backup in reversed(self.backups.backups())]


def wire(root: Path, runner: QtProcessRunner, rclone: Path) -> Guarded:
    config, state = root / "config", root / "state"
    keyring = InMemoryCredentialStore()
    accounts = TomlAccountRepository(config / "accounts.toml")
    configs = RcloneConfigStore(
        config / "rclone", state / "rclone", root / "cache", credentials=keyring
    )
    backups = ConfigBackupStore(config, state)

    def saved_account(account_id: AccountId) -> CloudAccount | None:
        profile = accounts.get(account_id)
        return profile.account if profile is not None else None

    guard = EmptyFolderGuard(
        JsonFolderHistory(state / "folders-with-files.json"),
        lambda folder: holds_files(folder, ignored=frozenset({ACCESS_CHECK_FILE})),
        saved_account,
    )

    def folder_problem(account: CloudAccount) -> str | None:
        problem = check_sync_folder(
            account.sync_target.local_path,
            account.sync_target.direction,
            FolderRules(),  # pytest works in /tmp, which the standard rules refuse
            expected_mount=account.sync_target.mount_point,
        )
        return None if problem is None else str(problem.issue)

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
            protected_folders=[config, state, root / "data"],
            find_processes=list,
            on_status_changed=lambda status: guard.on_status(status),
        ),
    )
    sync = SyncService(
        factory.get,
        accounts=lambda: [p.account for p in accounts.list_all()],
        folder_problem=folder_problem,
        emptied_folder=guard.problem,
        back_up=backups.back_up,
    )
    app = Application(
        root=root,
        rclone=rclone,
        runner=runner,
        accounts=accounts,
        configs=configs,
        sync=sync,
        directions=DirectionChange(
            repository=accounts, status_of=sync.status, back_up=backups.back_up
        ),
        disconnection=AccountDisconnection(
            repository=accounts,
            status_of=sync.status,
            cleanups={ProviderType.GOOGLE_DRIVE: GoogleDriveAccountCleanup(configs)},
            back_up=backups.back_up,
        ),
        online=root / "online",
        backups=root / "data" / "backups",
        extra=root / "extra-arguments",
        keyring=keyring,
    )
    return Guarded(app, guard, backups)


@pytest.fixture
def guarded(qapp: QCoreApplication, tmp_path: Path) -> Iterator[Guarded]:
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
    yield wire(tmp_path, runner, rclone)
    runner.shutdown(grace_period=1)


FILES = {"a.txt": "a", "b.txt": "b", "c.txt": "c"}


def add_account(
    guarded: Guarded,
    direction: SyncDirection = SyncDirection.BIDIRECTIONAL,
    content: dict[str, str] = FILES,
) -> AccountProfile:
    """A signed-in account with ``content`` on this computer."""
    app = guarded.app
    local = app.root / "home" / "Drive"
    local.mkdir(parents=True)
    app.online.mkdir()
    for name, text in content.items():
        (local / name).write_text(text)
    profile = AccountProfile(
        account=CloudAccount(
            id=new_account_id(ProviderType.GOOGLE_DRIVE),
            display_name="Work",
            provider=ProviderType.GOOGLE_DRIVE,
            sync_target=SyncTarget(
                local_path=local,
                remote_path=PurePosixPath(app.online.as_posix()),
                direction=direction,
            ),
        ),
        created_at=datetime.now(UTC),
    )
    app.accounts.save(profile)
    sign_in(app, profile)
    return profile


def finish(guarded: Guarded, profile: AccountProfile) -> SyncStatus:
    wait_until(lambda: not guarded.sync.status(profile.account).is_active, 30_000)
    return guarded.sync.status(profile.account)


def reconciled(guarded: Guarded) -> AccountProfile:
    """A two-way account whose folders hold :data:`FILES` on both sides."""
    profile = add_account(guarded)
    guarded.sync.reconcile(profile.account, confirmed=True)
    status = finish(guarded, profile)
    assert status.state is SyncState.STOPPED, status.error_message
    assert files(guarded.app.online) == FILES
    return profile


def run(guarded: Guarded, profile: AccountProfile) -> SyncStatus:
    guarded.sync.sync_now(profile.account)
    return finish(guarded, profile)


def test_an_emptied_folder_passes_three_protections_only_when_confirmed(
    guarded: Guarded,
) -> None:
    profile = reconciled(guarded)
    local, online = profile.account.sync_target.local_path, guarded.app.online
    for name in FILES:
        (local / name).unlink()  # "rm *": the hidden check file stays

    # 1. The emptied-folder guard: rclone does not even start.
    runs = guarded.runs()
    with pytest.raises(EmptyFolderError):
        guarded.sync.sync_now(profile.account)
    assert guarded.runs() == runs

    # 2. Emptied on purpose; the deletion limit (50 %) still stops the run.
    guarded.guard.accept_empty(profile.account)
    status = run(guarded, profile)
    assert status.deletion_limit_exceeded
    assert files(online) == FILES

    # 3. Only the confirmed run deletes, after backing up the settings.
    guarded.sync.sync_past_deletion_limit(profile.account, confirmed=True)
    assert finish(guarded, profile).state is SyncState.STOPPED
    assert files(online) == {}
    assert guarded.backup_reasons()[-1] == "before deleting past the limit of 'Work'"


def test_a_folder_that_is_gone_never_looks_like_deleted_files(
    guarded: Guarded,
) -> None:
    profile = reconciled(guarded)
    local = profile.account.sync_target.local_path
    local.rename(local.with_name("Drive (moved)"))

    runs = guarded.runs()
    with pytest.raises(LocalFolderError, match=r"^missing$"):
        guarded.sync.sync_now(profile.account)
    assert guarded.runs() == runs
    assert not local.exists()  # never recreated empty
    assert files(guarded.app.online) == FILES


def test_a_drive_that_is_not_mounted_stops_everything(guarded: Guarded) -> None:
    profile = reconciled(guarded)
    local = profile.account.sync_target.local_path
    # Saved when the account was added on a removable drive, now unplugged:
    # what is left is the empty mount point folder.
    unplugged = replace(
        profile,
        account=replace(
            profile.account,
            sync_target=replace(
                profile.account.sync_target, mount_point=Path("/media/u/USB")
            ),
        ),
    )
    guarded.app.accounts.save(unplugged)
    for path in local.iterdir():
        path.unlink()

    runs = guarded.runs()
    with pytest.raises(LocalFolderError, match=r"^drive_not_mounted$"):
        guarded.sync.sync_now(unplugged.account)
    assert guarded.runs() == runs
    assert files(guarded.app.online) == FILES


def test_a_file_deleted_online_is_kept_in_the_backup_folder(
    guarded: Guarded,
) -> None:
    profile = reconciled(guarded)
    local = profile.account.sync_target.local_path
    (guarded.app.online / "a.txt").unlink()

    assert run(guarded, profile).state is SyncState.STOPPED
    assert not (local / "a.txt").exists()
    kept = [p for p in guarded.app.backups.rglob("a.txt") if p.is_file()]
    assert [p.read_text() for p in kept] == ["a"]


def test_download_only_never_deletes_on_this_computer(guarded: Guarded) -> None:
    profile = add_account(guarded, SyncDirection.DOWNLOAD_ONLY, content={})
    online, local = guarded.app.online, profile.account.sync_target.local_path
    for name, text in FILES.items():
        (online / name).write_text(text)
    assert run(guarded, profile).state is SyncState.STOPPED
    assert files(local) == FILES

    for name in FILES:
        (online / name).unlink()  # emptied online
    assert run(guarded, profile).state is SyncState.STOPPED
    assert files(local) == FILES


def test_upload_only_never_deletes_online(guarded: Guarded) -> None:
    profile = add_account(guarded, SyncDirection.UPLOAD_ONLY)
    assert run(guarded, profile).state is SyncState.STOPPED
    assert files(guarded.app.online) == FILES

    for name in FILES:
        (profile.account.sync_target.local_path / name).unlink()
    assert run(guarded, profile).state is SyncState.STOPPED
    assert files(guarded.app.online) == FILES


def test_back_to_two_way_carries_out_what_the_warning_said(
    guarded: Guarded,
) -> None:
    """A file deleted here while upload-only is deleted online once two-way
    again: the change is marked dangerous, confirmed, and backed up first."""
    profile = reconciled(guarded)
    local, online = profile.account.sync_target.local_path, guarded.app.online
    upload_only = guarded.app.directions.change(
        profile, SyncDirection.UPLOAD_ONLY, confirmed=True
    )
    (local / "a.txt").unlink()
    assert run(guarded, upload_only).state is SyncState.STOPPED
    assert "a.txt" in files(online)  # one-way: nothing deleted online

    risks = guarded.app.directions.risks(upload_only, SyncDirection.BIDIRECTIONAL)
    assert needs_confirmation(risks)
    two_way = guarded.app.directions.change(
        upload_only, SyncDirection.BIDIRECTIONAL, confirmed=True
    )
    assert run(guarded, two_way).state is SyncState.STOPPED
    assert "a.txt" not in files(online)
    assert guarded.backup_reasons()[-2:] == [
        "before changing the direction of 'Work'",
        "before changing the direction of 'Work'",
    ]


def test_settings_are_backed_up_before_the_first_merge_and_a_removal(
    guarded: Guarded,
) -> None:
    profile = reconciled(guarded)
    guarded.app.disconnection.disconnect(profile)
    reasons = guarded.backup_reasons()
    assert reasons[0] == "before reconciling 'Work'"
    assert reasons[-1] == "before removing account 'Work'"
    newest = guarded.backups.backups()[0].path
    assert (newest / "config" / "accounts.toml").read_text().count("Work") == 1
    # The account's files are never touched by its removal.
    assert files(profile.account.sync_target.local_path) == FILES
