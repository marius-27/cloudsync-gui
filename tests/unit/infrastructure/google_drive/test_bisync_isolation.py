"""Each profile's bisync state stays its own: folders, sign-in, lifetime."""

import json
import stat
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SyncState,
    SyncTarget,
)
from cloudsync_gui.infrastructure.providers.google_drive import RECONCILED_MARKER
from tests.unit.infrastructure.google_drive.test_download import OK
from tests.unit.infrastructure.google_drive.test_provider import Harness


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def account(harness: Harness, account_id: str) -> CloudAccount:
    folder = harness.root / f"Drive-{account_id}"
    folder.mkdir()
    created = CloudAccount(
        id=AccountId(account_id),
        display_name=account_id,
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
    )
    harness.sign_in(created, refresh_token=f"1//{account_id}")
    return created


def reconcile(harness: Harness, target: CloudAccount) -> None:
    harness.provider.reconcile(target)
    harness.runner.last.finish(OK)
    assert harness.provider.get_status(target).state is SyncState.STOPPED


def option(arguments: tuple[str, ...], name: str) -> str:
    return arguments[arguments.index(name) + 1]


def test_every_profile_has_its_own_state_and_backups(harness: Harness) -> None:
    work, home = account(harness, "work"), account(harness, "home")
    harness.provider.reconcile(work)
    work_run = harness.runner.last.spec.arguments
    harness.runner.last.finish(OK)
    harness.provider.reconcile(home)
    home_run = harness.runner.last.spec.arguments

    # Both remotes are called "gdrive": only the working directory keeps
    # one Google account's listings away from the other's.
    assert option(work_run, "--workdir") == str(harness.store.workdir(work.id))
    assert option(home_run, "--workdir") == str(harness.store.workdir(home.id))
    assert option(work_run, "--workdir") != option(home_run, "--workdir")
    assert Path(option(work_run, "--backup-dir1")).parent.name == "work"
    assert Path(option(home_run, "--backup-dir1")).parent.name == "home"
    assert option(work_run, "--config") != option(home_run, "--config")
    assert option(work_run, "--cache-dir") != option(home_run, "--cache-dir")


def test_reconciling_one_profile_does_not_reconcile_another(
    harness: Harness,
) -> None:
    work, home = account(harness, "work"), account(harness, "home")
    reconcile(harness, work)

    harness.provider.sync_now(home)
    assert harness.provider.get_status(home).reconciliation_required
    harness.provider.sync_now(work)
    assert harness.provider.get_status(work).state is SyncState.SYNCING


def test_state_is_private_and_never_rclones_default(harness: Harness) -> None:
    work = account(harness, "work")
    workdir = harness.store.workdir(work.id)
    workdir.mkdir(parents=True)
    workdir.chmod(0o755)  # loosened by hand: repaired before the next run

    harness.provider.reconcile(work)

    assert stat.S_IMODE(workdir.stat().st_mode) == 0o700
    used = Path(option(harness.runner.last.spec.arguments, "--workdir"))
    assert used.is_relative_to(harness.root / "state")
    assert ".cache/rclone" not in str(used)


def test_signing_in_anew_asks_for_a_new_reconciliation(harness: Harness) -> None:
    work = account(harness, "work")
    reconcile(harness, work)

    # The same Google account or another one: the listings cannot tell.
    harness.store.save_token(
        work.id, json.dumps({"access_token": "z", "refresh_token": "1//someone-else"})
    )
    harness.provider.sync_now(work)

    status = harness.provider.get_status(work)
    assert status.reconciliation_required
    assert len(harness.runner.runs) == 1  # nothing compared with old listings


def test_refreshed_access_keeps_the_reconciliation(harness: Harness) -> None:
    work = account(harness, "work")
    reconcile(harness, work)

    # rclone renews the short-lived access token; the sign-in stays the same.
    config = harness.store.config_file(work.id)
    text = config.read_text().replace('"access_token": "x"', '"access_token": "y"')
    config.write_text(text)
    harness.provider.sync_now(work)

    assert harness.provider.get_status(work).state is SyncState.SYNCING


def test_token_without_refresh_token_needs_a_sign_in(harness: Harness) -> None:
    work = account(harness, "work")
    config = harness.store.config_file(work.id)
    lines = [
        line for line in config.read_text().splitlines() if not line.startswith("token")
    ]
    config.write_text("\n".join([*lines, 'token = {"access_token":"x"}', ""]))

    harness.provider.sync_now(work)

    status = harness.provider.get_status(work)
    assert status.sign_in_required
    assert not status.reconciliation_required
    assert harness.runner.runs == []


def test_disconnecting_removes_the_state_but_keeps_backups(
    harness: Harness,
) -> None:
    work = account(harness, "work")
    harness.provider.reconcile(work)
    run = harness.runner.last
    backup = Path(option(run.spec.arguments, "--backup-dir1"))
    backup.mkdir()
    (backup / "kept.txt").write_text("the user's file")
    run.finish(OK)
    workdir = harness.store.workdir(work.id)
    assert json.loads((workdir / RECONCILED_MARKER).read_text())["sign_in"]

    harness.store.remove(work.id)

    assert not workdir.exists()
    assert (backup / "kept.txt").read_text() == "the user's file"
