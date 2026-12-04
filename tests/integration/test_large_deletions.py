"""Large deletions, the kind a mistake makes, stop before anything is lost.

Google Drive: the real rclone, two-way, on 2 000 files in 20 folders, a local
folder playing the part of Drive. bisync's ``--max-delete`` (the account's
limit, a percentage) stops a run that would delete too many files on either
side; a run the user confirms carries them out once, keeping a copy of every
file deleted here.

OneDrive: a script that applies the client v2.5.12's own rule, as read in its
source (``sync.d``, ``uploadDeletedItem``): for each item deleted on this
computer, the item and, for a folder, its direct children are counted; if
that reaches ``classify_as_big_delete`` (``>=``) and ``--force`` was not
given, the client prints its three ERROR lines and exits without deleting
that item online. The threshold is read from the configuration the provider
writes, so the account's limit is what is tested.
"""

import json
import shutil
import sys
import time
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.google_drive.bisync import ACCESS_CHECK_FILE
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    ClientDetection,
    OneDriveConfig,
    OneDriveConfigStore,
    OneDriveProvider,
)
from tests.integration.test_google_drive_download import REAL_RCLONE, Setup
from tests.integration.test_qt_process_runner import wait_until
from tests.onedrive_database import create_client_database

FOLDERS, PER_FOLDER = 20, 100  # 2 000 files

CLIENT = """#!{python}
import json, os, re, shutil, sqlite3, sys
arguments = sys.argv[1:]
confdir = arguments[arguments.index("--confdir") + 1]
with open(os.path.join(confdir, "config")) as config_file:
    config = dict(re.findall(r'^(\\w+) = "(.*)"$', config_file.read(), re.M))
local, limit = config["sync_dir"], int(config["classify_as_big_delete"])
online = {online!r}
with open({log!r}, "a") as log:
    log.write(json.dumps(arguments) + "\\n")
database = sqlite3.connect(os.path.join(confdir, "items.sqlite3"))
database.execute("CREATE TABLE IF NOT EXISTS item (driveId TEXT, id TEXT)")
database.close()
known_file = os.path.join(confdir, "known.json")
known = set(json.load(open(known_file)))  # its database of synchronized items
print("Starting a sync with Microsoft OneDrive", flush=True)
missing = sorted(p for p in known if not os.path.lexists(os.path.join(local, p)))
deleted = [p for p in missing if not any(p.startswith(q + "/") for q in missing)]
try:
    for path in deleted:
        children = [p for p in known if os.path.dirname(p) == path]
        is_folder = any(p.startswith(path + "/") for p in known)
        items = len(children) + 1 if is_folder else 1
        if items >= limit and "--force" not in arguments:
            print("ERROR: An attempt to remove a large volume of data from OneDrive "
                  "has been detected. Exiting client to preserve your data on "
                  "Microsoft OneDrive", flush=True)
            print(f"ERROR: The total number of items being deleted is: {{items}}",
                  flush=True)
            print("ERROR: To delete a large volume of data use --force or increase "
                  "the config value 'classify_as_big_delete' to a larger value",
                  flush=True)
            sys.exit(1)
        print(f"Deleting item from Microsoft OneDrive: {{path}}", flush=True)
        target = os.path.join(online, path)
        shutil.rmtree(target) if os.path.isdir(target) else os.remove(target)
        known = {{p for p in known if p != path and not p.startswith(path + "/")}}
finally:
    with open(known_file, "w") as out:
        json.dump(sorted(known), out)
print("Sync with Microsoft OneDrive is complete", flush=True)
"""


def make_files(folder: Path, folders: int, per_folder: int) -> None:
    for number in range(folders):
        sub = folder / f"folder{number:02}"
        sub.mkdir(parents=True)
        for item in range(per_folder):
            (sub / f"file{item:03}.txt").write_text(f"{number}/{item}")


def count(folder: Path) -> int:
    """The user's files: bisync's check file, kept on both sides, is not one."""
    return sum(
        1
        for path in folder.rglob("*")
        if path.is_file() and path.name != ACCESS_CHECK_FILE
    )


# --- OneDrive ---------------------------------------------------------------------


class OneDrive:
    """A two-way OneDrive account in step with its simulated online side."""

    def __init__(self, root: Path) -> None:
        self.local = root / "OneDrive"
        self.online = root / "online"
        self.log = root / "commands.jsonl"
        make_files(self.local, folders=3, per_folder=150)
        (self.local / "small").mkdir()
        for item in range(98):  # with the folder: 99 items
            (self.local / "small" / f"note{item:02}.txt").write_text(str(item))
        shutil.copytree(self.local, self.online)
        client = root / "onedrive"
        client.write_text(
            CLIENT.format(
                python=sys.executable, online=str(self.online), log=str(self.log)
            )
        )
        client.chmod(0o755)
        self.account = CloudAccount(
            id=AccountId("onedrive-deletions"),
            display_name="Deletions",
            provider=ProviderType.ONEDRIVE,
            sync_target=SyncTarget(
                local_path=self.local, remote_path=PurePosixPath("/")
            ),
        )
        self.store = OneDriveConfigStore(root / "config")
        self.store.write(self.account.id, OneDriveConfig.for_account(self.account))
        config_dir = self.store.config_dir(self.account.id)
        (config_dir / TOKEN_FILE_NAME).write_text("token")
        create_client_database(config_dir)
        known = sorted(
            path.relative_to(self.local).as_posix() for path in self.local.rglob("*")
        )
        (config_dir / "known.json").write_text(json.dumps(known))
        self.store.mark_two_way_ready(self.account.id, self.local)
        detection = ClientDetection(
            info=EngineInfo(name="onedrive", installed=True, version="v2.5.12"),
            executable=client,
        )
        self.runner = QtProcessRunner()
        self.provider = OneDriveProvider(
            self.runner,
            self.store,
            detect=lambda: detection,
            protected_folders=[root / "config"],
            find_instances=list,
        )

    def with_limit(self, limit: int) -> None:
        target = replace(self.account.sync_target, deletion_limit=limit)
        self.account = replace(self.account, sync_target=target)

    def run(self, *, confirmed: bool = False) -> SyncStatus:
        if confirmed:
            self.provider.sync_past_deletion_limit(self.account)
        else:
            self.provider.sync_now(self.account)
        wait_until(lambda: not self.status().is_active, timeout_ms=20_000)
        return self.status()

    def status(self) -> SyncStatus:
        return self.provider.get_status(self.account)

    def forced(self) -> list[bool]:
        """For each run so far, whether the client was given --force."""
        return [
            "--force" in json.loads(line) for line in self.log.read_text().splitlines()
        ]


@pytest.fixture
def onedrive(qapp: QCoreApplication, tmp_path: Path) -> Iterator[OneDrive]:
    made = OneDrive(tmp_path)
    yield made
    made.runner.shutdown(grace_period=2)


def test_onedrive_a_deleted_folder_past_the_limit_stays_online(
    onedrive: OneDrive,
) -> None:
    shutil.rmtree(onedrive.local / "folder00")  # 150 files

    status = onedrive.run()

    assert status.state is SyncState.ERROR
    assert status.deletion_limit_exceeded
    assert count(onedrive.online / "folder00") == 150  # nothing deleted online


def test_onedrive_the_limit_counts_each_folder_with_its_items(
    onedrive: OneDrive,
) -> None:
    """With the default of 100, a folder of 98 files (99 items) is deleted
    online; one more file in it and the run stops (the client compares with
    >=, so 99 files and the folder itself reach 100)."""
    shutil.rmtree(onedrive.local / "small")
    assert onedrive.run().state is SyncState.STOPPED
    assert not (onedrive.online / "small").exists()

    (onedrive.local / "small").mkdir()
    for item in range(99):
        (onedrive.local / "small" / f"note{item:02}.txt").write_text(str(item))
    (onedrive.online / "small").mkdir()
    for item in range(99):
        (onedrive.online / "small" / f"note{item:02}.txt").write_text(str(item))
    known_file = onedrive.store.config_dir(onedrive.account.id) / "known.json"
    known = json.loads(known_file.read_text())
    known += ["small", *(f"small/note{item:02}.txt" for item in range(99))]
    known_file.write_text(json.dumps(sorted(known)))

    shutil.rmtree(onedrive.local / "small")
    status = onedrive.run()
    assert status.deletion_limit_exceeded
    assert count(onedrive.online / "small") == 99


def test_onedrive_files_deleted_one_by_one_are_not_limited(
    onedrive: OneDrive,
) -> None:
    """The client's limit is per deleted folder: emptying three folders file
    by file deletes 450 files online without stopping (D21)."""
    for number in range(3):
        for path in (onedrive.local / f"folder{number:02}").iterdir():
            path.unlink()

    assert onedrive.run().state is SyncState.STOPPED
    assert count(onedrive.online) == 98  # only the small folder is left


def test_onedrive_a_confirmed_run_deletes_once_then_the_limit_is_back(
    onedrive: OneDrive,
) -> None:
    shutil.rmtree(onedrive.local / "folder00")
    assert onedrive.run().deletion_limit_exceeded

    status = onedrive.run(confirmed=True)

    assert status.state is SyncState.STOPPED, status.error_message
    assert not (onedrive.online / "folder00").exists()
    shutil.rmtree(onedrive.local / "folder01")
    assert onedrive.run().deletion_limit_exceeded
    assert count(onedrive.online / "folder01") == 150
    assert onedrive.forced() == [False, True, False]


def test_onedrive_the_accounts_limit_reaches_the_client(onedrive: OneDrive) -> None:
    onedrive.with_limit(500)
    shutil.rmtree(onedrive.local / "folder00")

    assert onedrive.run().state is SyncState.STOPPED
    assert not (onedrive.online / "folder00").exists()
    assert onedrive.forced() == [False]


# --- Google Drive -----------------------------------------------------------------

google_only = pytest.mark.skipif(REAL_RCLONE is None, reason="rclone not installed")


@pytest.fixture
def google(qapp: QCoreApplication, tmp_path: Path) -> Setup:
    if REAL_RCLONE is None:
        pytest.skip("rclone not installed")
    from cloudsync_gui.domain.models import SyncDirection

    setup = Setup(tmp_path, SyncDirection.BIDIRECTIONAL)
    setup.remote.mkdir()
    make_files(setup.local, FOLDERS, PER_FOLDER)
    setup.provider.reconcile(setup.account)
    wait_until(lambda: not setup.status().is_active, timeout_ms=60_000)
    assert setup.status().state is SyncState.STOPPED, setup.status().error_message
    assert count(setup.remote) == FOLDERS * PER_FOLDER
    return setup


def google_run(setup: Setup, *, confirmed: bool = False) -> SyncStatus:
    if confirmed:
        setup.provider.sync_past_deletion_limit(setup.account)
    else:
        setup.provider.sync_now(setup.account)
    wait_until(lambda: not setup.status().is_active, timeout_ms=60_000)
    return setup.status()


@google_only
def test_google_most_files_deleted_here_are_not_deleted_online(google: Setup) -> None:
    for number in range(15):  # 1 500 of 2 000 files: 75 %
        shutil.rmtree(google.local / f"folder{number:02}")

    status = google_run(google)

    assert status.state is SyncState.ERROR
    assert status.deletion_limit_exceeded
    assert count(google.remote) == 2000


@google_only
def test_google_most_files_deleted_online_are_kept_here(google: Setup) -> None:
    for number in range(15):
        shutil.rmtree(google.remote / f"folder{number:02}")

    status = google_run(google)

    assert status.deletion_limit_exceeded
    assert count(google.local) == 2000


@google_only
def test_google_a_confirmed_run_deletes_once_and_keeps_copies(google: Setup) -> None:
    for number in range(15):
        shutil.rmtree(google.remote / f"folder{number:02}")
    assert google_run(google).deletion_limit_exceeded

    started = time.monotonic()
    status = google_run(google, confirmed=True)
    elapsed = time.monotonic() - started

    assert status.state is SyncState.STOPPED, status.error_message
    assert count(google.local) == 500
    # Every file deleted on this computer can be found again.
    assert count(google.backups) == 1500
    assert elapsed < 60, f"1 500 deletions took {elapsed:.1f} s"

    # The limit is back for the next run.
    for number in range(15, 19):  # 400 of the 500 left: 80 %
        shutil.rmtree(google.local / f"folder{number:02}")
    assert google_run(google).deletion_limit_exceeded
    assert count(google.remote) == 500


@google_only
@pytest.mark.parametrize(("deleted", "stops"), [(9, False), (11, True)])
def test_google_the_limit_is_a_share_of_the_files(
    google: Setup, deleted: int, stops: bool
) -> None:
    """The default 50 %: deleting 45 % goes through, 55 % stops."""
    for number in range(deleted):
        shutil.rmtree(google.local / f"folder{number:02}")

    status = google_run(google)

    assert status.deletion_limit_exceeded is stops, status.error_message
    expected = 2000 if stops else 2000 - deleted * PER_FOLDER
    assert count(google.remote) == expected
