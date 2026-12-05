"""Recognising an unusable sign-in, and signing in again without losing one."""

import json
from pathlib import Path

import pytest

from cloudsync_gui.application.accounts import AuthorizationResult
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    DriveSettings,
    GoogleDriveAuthorization,
    GoogleDriveProvider,
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.google_drive.authorization import (
    TOKEN_END,
    TOKEN_START,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    is_authentication_failure as rclone_auth_failure,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    REDIRECT_URI,
    TOKEN_FILE_NAME,
    OneDriveAuthorization,
    OneDriveConfigStore,
)
from cloudsync_gui.infrastructure.providers.onedrive.authorization import (
    PREVIOUS_TOKEN_FILE_NAME,
    URL_FILE_NAME,
    WAITING_MESSAGE,
)
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    is_authentication_failure as onedrive_auth_failure,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import SIGN_IN_EXPIRED
from tests.fakes import FakeProcessRunner
from tests.unit.infrastructure.google_drive.test_provider import USABLE
from tests.unit.infrastructure.onedrive.test_provider import Harness

# --- the domain --------------------------------------------------------------


def test_only_an_error_can_require_a_sign_in() -> None:
    with pytest.raises(DomainValidationError):
        SyncStatus(account_id=AccountId("a"), sign_in_required=True)
    failed = SyncStatus(account_id=AccountId("a"), state=SyncState.STARTING).fail(
        "expired", sign_in_required=True
    )
    assert failed.sign_in_required
    restarted = failed.transition_to(SyncState.STARTING)
    assert not restarted.sign_in_required
    assert restarted.error_message is None


def test_ordinary_failures_do_not_require_a_sign_in() -> None:
    status = SyncStatus(account_id=AccountId("a"), state=SyncState.IDLE)
    assert not status.fail("disk full").sign_in_required


# --- the engines' messages ----------------------------------------------------

ONEDRIVE_REAUTH_MESSAGES = [
    # Verbatim from the onedrive v2.5.12 binary.
    "ERROR: You will need to issue a --reauth and re-authorise this client to "
    "obtain a fresh auth token.",
    "ERROR: Check your configuration as your refresh_token may be empty or invalid. "
    "You may need to issue a --reauth and re-authorise this client.",
    "ERROR: Check your configuration as your existing refresh_token generated an "
    "invalid request. You may need to issue a --reauth and re-authorise this client.",
    "ERROR: Authentication scope needs to be updated. Use --reauth and "
    "re-authenticate client.",
]


@pytest.mark.parametrize("line", ONEDRIVE_REAUTH_MESSAGES)
def test_onedrive_reauth_messages(line: str) -> None:
    assert onedrive_auth_failure(line)


@pytest.mark.parametrize(
    "line",
    [
        "Microsoft OneDrive OAuth2 Access Token has expired. Must generate a new "
        "Microsoft OneDrive OAuth2 Access Token",
        "Sync with Microsoft OneDrive is complete",
        "Uploading new file: reauth-notes.txt ... done",
    ],
)
def test_onedrive_routine_messages(line: str) -> None:
    assert not onedrive_auth_failure(line)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("failed to get token - please run: rclone config reconnect gdrive: - x", True),
        ('empty token found - please run "rclone config reconnect gdrive:"', True),
        ('oauth2: "invalid_grant" "Token has been expired or revoked."', True),
        ("Failed to create file system: dial tcp: no route to host", False),
        ("Transferred: 1 / 1, 100%", False),
    ],
)
def test_rclone_messages(line: str, expected: bool) -> None:
    assert rclone_auth_failure(line) is expected


# --- the providers -----------------------------------------------------------


def test_onedrive_expired_sign_in_is_reported_as_such(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.sign_in()
    harness.provider.start_sync(harness.account)
    run = harness.runner.last
    run.emit(ONEDRIVE_REAUTH_MESSAGES[0], OutputStream.STDERR)
    run.emit("Attempting to perform a database vacuum ...")
    run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    status = harness.status()
    assert status.state is SyncState.ERROR
    assert status.sign_in_required
    assert status.error_message == SIGN_IN_EXPIRED
    assert harness.changes[-1] == status

    # The flag belongs to that run only.
    harness.provider.start_sync(harness.account)
    harness.runner.last.finish(ProcessResult(exit_status=ExitStatus.CRASHED))
    assert not harness.status().sign_in_required


def test_onedrive_not_signed_in_requires_a_sign_in(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    harness.provider.start_sync(harness.account)
    assert harness.status().sign_in_required


def test_google_not_signed_in_requires_a_sign_in(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    store = RcloneConfigStore(tmp_path / "c", tmp_path / "s", tmp_path / "k")
    provider = GoogleDriveProvider(FakeProcessRunner(), store, detect=lambda: USABLE)
    provider.start_sync(google_account)
    assert provider.get_status(google_account).sign_in_required


# --- signing in again: OneDrive ---------------------------------------------


@pytest.fixture
def onedrive(
    tmp_path: Path, onedrive_account: CloudAccount
) -> tuple[FakeProcessRunner, OneDriveConfigStore, Path]:
    runner = FakeProcessRunner()
    store = OneDriveConfigStore(tmp_path / "config")
    config_dir = store.config_dir(onedrive_account.id)
    config_dir.mkdir(parents=True)
    (config_dir / TOKEN_FILE_NAME).write_text("old-token")
    return runner, store, config_dir


def renewal(
    account: CloudAccount, runner: FakeProcessRunner, store: OneDriveConfigStore
) -> tuple[OneDriveAuthorization, list[AuthorizationResult]]:
    session = OneDriveAuthorization(
        account,
        runner=runner,
        config_store=store,
        executable=Path("/usr/bin/onedrive"),
        renew=True,
    )
    results: list[AuthorizationResult] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    return session, results


def offer_page(session: OneDriveAuthorization, runner: FakeProcessRunner) -> None:
    (session.sign_in_dir / URL_FILE_NAME).write_text(
        "https://login.microsoftonline.com/x"
    )
    runner.last.emit(WAITING_MESSAGE)


def test_without_renew_an_existing_token_is_enough(
    onedrive: tuple[FakeProcessRunner, OneDriveConfigStore, Path],
    onedrive_account: CloudAccount,
) -> None:
    runner, store, _ = onedrive
    session = OneDriveAuthorization(
        onedrive_account,
        runner=runner,
        config_store=store,
        executable=Path("/usr/bin/onedrive"),
    )
    results: list[AuthorizationResult] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    assert results == [AuthorizationResult.success()]
    assert runner.runs == []


def test_renewal_replaces_the_token(
    onedrive: tuple[FakeProcessRunner, OneDriveConfigStore, Path],
    onedrive_account: CloudAccount,
) -> None:
    runner, store, config_dir = onedrive
    session, results = renewal(onedrive_account, runner, store)
    # The client must not see the old token, or it would not ask for a sign-in.
    assert not (config_dir / TOKEN_FILE_NAME).exists()
    assert (config_dir / PREVIOUS_TOKEN_FILE_NAME).read_text() == "old-token"

    offer_page(session, runner)
    session.submit_response(f"{REDIRECT_URI}?code=new")
    (config_dir / TOKEN_FILE_NAME).write_text("new-token")
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))

    assert results == [AuthorizationResult.success()]
    assert (config_dir / TOKEN_FILE_NAME).read_text() == "new-token"
    assert not (config_dir / PREVIOUS_TOKEN_FILE_NAME).exists()


@pytest.mark.parametrize("ending", ["cancel", "rejected", "crash"])
def test_unsuccessful_renewal_keeps_the_old_token(
    onedrive: tuple[FakeProcessRunner, OneDriveConfigStore, Path],
    onedrive_account: CloudAccount,
    ending: str,
) -> None:
    runner, store, config_dir = onedrive
    session, results = renewal(onedrive_account, runner, store)
    offer_page(session, runner)
    if ending == "cancel":
        session.cancel()
        runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    elif ending == "rejected":
        runner.last.emit("AADSTS70000: The provided grant has expired.")
        runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    else:
        runner.last.finish(ProcessResult(exit_status=ExitStatus.CRASHED))

    assert not results[0].signed_in
    assert (config_dir / TOKEN_FILE_NAME).read_text() == "old-token"
    assert not (config_dir / PREVIOUS_TOKEN_FILE_NAME).exists()


def test_token_set_aside_by_a_crash_is_put_back(
    onedrive: tuple[FakeProcessRunner, OneDriveConfigStore, Path],
    onedrive_account: CloudAccount,
) -> None:
    runner, store, config_dir = onedrive
    (config_dir / TOKEN_FILE_NAME).rename(config_dir / PREVIOUS_TOKEN_FILE_NAME)
    session = OneDriveAuthorization(
        onedrive_account,
        runner=runner,
        config_store=store,
        executable=Path("/usr/bin/onedrive"),
    )
    results: list[AuthorizationResult] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    assert results == [AuthorizationResult.success()]
    assert (config_dir / TOKEN_FILE_NAME).read_text() == "old-token"


# --- signing in again: Google Drive -----------------------------------------

OLD = json.dumps({"access_token": "a", "refresh_token": "1//old"})
NEW = json.dumps({"access_token": "b", "refresh_token": "1//new"})


def google_renewal(
    tmp_path: Path, account: CloudAccount
) -> tuple[FakeProcessRunner, RcloneConfigStore, list[AuthorizationResult]]:
    runner = FakeProcessRunner()
    store = RcloneConfigStore(tmp_path / "c", tmp_path / "s", tmp_path / "k")
    store.write(account.id, DriveSettings())
    store.save_token(account.id, OLD)
    session = GoogleDriveAuthorization(
        account,
        runner=runner,
        config_store=store,
        executable=Path("/usr/bin/rclone"),
        renew=True,
    )
    results: list[AuthorizationResult] = []
    session.start(on_url=lambda _: None, on_finished=results.append)
    return runner, store, results


def test_google_renewal_runs_even_with_a_token(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    runner, store, results = google_renewal(tmp_path, google_account)
    assert len(runner.runs) == 1
    for line in (TOKEN_START, NEW, TOKEN_END):
        runner.last.emit(line)
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))
    assert results == [AuthorizationResult.success()]
    assert store.refresh_token(google_account.id) == "1//new"


def test_failed_google_renewal_keeps_the_old_token(
    tmp_path: Path, google_account: CloudAccount
) -> None:
    runner, store, results = google_renewal(tmp_path, google_account)
    runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert not results[0].signed_in
    assert store.refresh_token(google_account.id) == "1//old"
