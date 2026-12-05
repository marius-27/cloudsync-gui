"""Google Drive sign-in driven by a fake process runner: rclone is not run."""

import base64
import configparser
import json
from dataclasses import replace
from pathlib import Path

import pytest

from cloudsync_gui.application.accounts import AuthorizationResult
from cloudsync_gui.domain.models import (
    CloudAccount,
    OAuthClient,
    Secret,
    SyncDirection,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    FORBIDDEN_OPTIONS,
    FORBIDDEN_SUBCOMMANDS,
    REMOTE_NAME,
    DriveScope,
    DriveSettings,
    GoogleDriveAuthorization,
    GoogleDriveCommandBuilder,
    RcloneAccountFiles,
    RcloneConfigStore,
    authorization_blob,
    parse_token,
)
from cloudsync_gui.infrastructure.providers.google_drive.authorization import (
    TOKEN_END,
    TOKEN_START,
    explain_failure,
)
from tests.fakes import FakeProcessRunner, FakeRun

EXECUTABLE = Path("/usr/bin/rclone")
LINK = "http://127.0.0.1:53682/auth?state=jTlWNYXFaYLbtyKeRi30MQ"
TOKEN = {
    "access_token": "ya29.a0-secret%value",
    "token_type": "Bearer",
    "refresh_token": "1//0g-refresh",
    "expiry": "2026-11-25T10:00:00Z",
}


def decode_blob(blob: str) -> object:
    return json.loads(base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4)))


def blob_of(arguments: tuple[str, ...]) -> object:
    """The options passed right after ``authorize drive``."""
    return decode_blob(arguments[arguments.index("authorize") + 2])


class Recorder:
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.results: list[AuthorizationResult] = []


@pytest.fixture
def runner() -> FakeProcessRunner:
    return FakeProcessRunner()


@pytest.fixture
def store(tmp_path: Path) -> RcloneConfigStore:
    return RcloneConfigStore(
        tmp_path / "config", tmp_path / "state", tmp_path / "cache"
    )


def make_session(
    account: CloudAccount, runner: FakeProcessRunner, store: RcloneConfigStore
) -> GoogleDriveAuthorization:
    return GoogleDriveAuthorization(
        account, runner=runner, config_store=store, executable=EXECUTABLE
    )


@pytest.fixture
def session(
    google_account: CloudAccount, runner: FakeProcessRunner, store: RcloneConfigStore
) -> GoogleDriveAuthorization:
    return make_session(google_account, runner, store)


def start(session: GoogleDriveAuthorization) -> Recorder:
    recorder = Recorder()
    session.start(on_url=recorder.urls.append, on_finished=recorder.results.append)
    return recorder


def rclone_offers_link(run: FakeRun) -> None:
    for line in [
        '2026/11/25 08:56:18 NOTICE: Make sure your Redirect URL is set to "x"',
        f"2026/11/25 08:56:18 NOTICE: Please go to the following link: {LINK}",
        "2026/11/25 08:56:18 NOTICE: Log in and authorize rclone for access",
        "2026/11/25 08:56:18 NOTICE: Waiting for code...",
    ]:
        run.emit(line, OutputStream.STDERR)


def rclone_prints_token(run: FakeRun, token: str) -> None:
    for line in [TOKEN_START, token, TOKEN_END]:
        run.emit(line)


def stored_token(store: RcloneConfigStore, account: CloudAccount) -> str | None:
    parser = configparser.RawConfigParser()
    parser.read(store.config_file(account.id))
    return parser.get(REMOTE_NAME, "token", fallback=None)


# --- the command -----------------------------------------------------------


def test_authorize_command(tmp_path: Path) -> None:
    files = RcloneAccountFiles(tmp_path / "rclone.conf", tmp_path / "cache")
    spec = GoogleDriveCommandBuilder(EXECUTABLE).authorize(
        files, DriveSettings(scope=DriveScope.READ_ONLY)
    )
    assert spec.arguments[:6] == (
        "--config",
        str(files.config_file),
        "--cache-dir",
        str(files.cache_dir),
        "--ask-password=false",
        "--color=NEVER",
    )
    assert spec.arguments[6:8] == ("authorize", "drive")
    assert spec.arguments[-1] == "--auth-no-open-browser"
    assert blob_of(spec.arguments) == {"scope": "drive.readonly"}
    assert spec.removed_environment_prefixes == ("RCLONE_",)
    assert not FORBIDDEN_SUBCOMMANDS.intersection(spec.arguments)
    assert not FORBIDDEN_OPTIONS.intersection(spec.arguments)


def test_blob_is_url_safe_and_never_carries_the_client() -> None:
    blob = authorization_blob(
        DriveSettings(client_id="id.apps", client_secret="s+/?~~~>>>")
    )
    assert "=" not in blob and "+" not in blob and "/" not in blob
    # The blob is a command-line argument, readable by every user in /proc.
    assert decode_blob(blob) == {"scope": "drive"}


# --- the token -------------------------------------------------------------


def test_token_json_is_compacted() -> None:
    assert json.loads(parse_token(json.dumps(TOKEN, indent=2))) == TOKEN
    assert "\n" not in parse_token(json.dumps(TOKEN, indent=2))


def test_token_inside_a_base64_blob_is_found() -> None:
    blob = base64.urlsafe_b64encode(
        json.dumps({"token": json.dumps(TOKEN)}).encode()
    ).decode()
    assert json.loads(parse_token(blob.rstrip("="))) == TOKEN


@pytest.mark.parametrize(
    "text", ["", "garbage!", "[]", '{"token_type": "Bearer"}', '{"access_token": 1}']
)
def test_non_tokens_are_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        parse_token(text)


def test_save_token_keeps_settings_and_rejects_bad_input(
    store: RcloneConfigStore, google_account: CloudAccount
) -> None:
    with pytest.raises(ValueError, match="not been configured"):
        store.save_token(google_account.id, "{}")
    store.write(google_account.id, DriveSettings())
    with pytest.raises(ValueError):
        store.save_token(google_account.id, "a\nb")
    store.save_token(google_account.id, parse_token(json.dumps(TOKEN)))
    assert store.has_token(google_account.id)
    parser = configparser.RawConfigParser()
    parser.read(store.config_file(google_account.id))
    assert parser.get(REMOTE_NAME, "scope") == "drive"
    assert store.config_file(google_account.id).stat().st_mode & 0o777 == 0o600


# --- the session -----------------------------------------------------------


def test_full_sign_in_stores_the_token(
    session: GoogleDriveAuthorization,
    runner: FakeProcessRunner,
    store: RcloneConfigStore,
    google_account: CloudAccount,
) -> None:
    recorder = start(session)
    assert session.is_active
    assert not session.needs_response
    rclone_offers_link(runner.last)
    assert recorder.urls == [LINK]

    rclone_prints_token(runner.last, json.dumps(TOKEN))
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))

    assert recorder.results == [AuthorizationResult.success()]
    token = stored_token(store, google_account)
    assert token is not None
    assert json.loads(token) == TOKEN
    assert not session.is_active


def test_token_never_appears_in_failure_messages(
    session: GoogleDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    rclone_prints_token(runner.last, json.dumps(TOKEN))
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    assert "secret" not in (recorder.results[0].message or "")


def test_download_only_account_asks_for_read_only_access(
    google_account: CloudAccount, runner: FakeProcessRunner, store: RcloneConfigStore
) -> None:
    account = replace(
        google_account,
        sync_target=replace(
            google_account.sync_target, direction=SyncDirection.DOWNLOAD_ONLY
        ),
    )
    start(make_session(account, runner, store))
    assert blob_of(runner.last.spec.arguments) == {"scope": "drive.readonly"}


def test_already_signed_in_account_finishes_without_a_process(
    session: GoogleDriveAuthorization,
    runner: FakeProcessRunner,
    store: RcloneConfigStore,
    google_account: CloudAccount,
) -> None:
    store.write(google_account.id, DriveSettings())
    store.save_token(google_account.id, json.dumps(TOKEN))
    recorder = start(session)
    assert recorder.results == [AuthorizationResult.success()]
    assert runner.runs == []


def test_port_in_use_is_explained(
    session: GoogleDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    runner.last.emit(
        "2026/11/25 08:56:36 NOTICE: Fatal error: config failed to refresh token: "
        "failed to start auth webserver: listen tcp 127.0.0.1:53682: bind: "
        "address already in use",
        OutputStream.STDERR,
    )
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=2))
    assert "port 53682" in (recorder.results[0].message or "")


def test_other_failures_show_rclone_message_without_timestamp(
    session: GoogleDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    runner.last.emit(
        "2026/11/25 09:00:00 NOTICE: Fatal error: access denied", OutputStream.STDERR
    )
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    assert recorder.results[0].message == (
        "Signing in did not complete. Fatal error: access denied"
    )


def test_unreadable_token_is_reported(
    session: GoogleDriveAuthorization,
    runner: FakeProcessRunner,
    store: RcloneConfigStore,
    google_account: CloudAccount,
) -> None:
    recorder = start(session)
    rclone_prints_token(runner.last, "garbage!")
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))
    assert "could not be saved" in (recorder.results[0].message or "")
    assert not store.has_token(google_account.id)


def test_cancel(session: GoogleDriveAuthorization, runner: FakeProcessRunner) -> None:
    recorder = start(session)
    rclone_offers_link(runner.last)
    session.cancel()
    assert runner.last.handle.stop_requests
    runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert recorder.results == [AuthorizationResult.failure("Sign-in was cancelled.")]


def test_nothing_can_be_pasted(session: GoogleDriveAuthorization) -> None:
    start(session)
    with pytest.raises(ValueError):
        session.submit_response("anything")


def test_rclone_that_cannot_start_is_reported(
    session: GoogleDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    runner.last.finish(ProcessResult(exit_status=ExitStatus.FAILED_TO_START))
    assert recorder.results == [
        AuthorizationResult.failure("rclone could not be started.")
    ]


def test_retry_and_no_double_start(
    session: GoogleDriveAuthorization, runner: FakeProcessRunner
) -> None:
    start(session)
    start(session)
    assert len(runner.runs) == 1
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    start(session)
    assert len(runner.runs) == 2


def test_failure_explanation_without_messages() -> None:
    assert explain_failure([]) == "Signing in did not complete."


def test_sign_in_uses_the_accounts_own_client(
    session: GoogleDriveAuthorization,
    runner: FakeProcessRunner,
    store: RcloneConfigStore,
    google_account: CloudAccount,
) -> None:
    client = OAuthClient(
        client_id="123-abc.apps.googleusercontent.com", client_secret="GOCSPX-s"
    )
    store.write(google_account.id, DriveSettings.with_client(DriveScope.FULL, client))
    start(session)
    spec = runner.last.spec
    assert blob_of(spec.arguments) == {"scope": "drive"}
    assert spec.environment["RCLONE_DRIVE_CLIENT_ID"] == client.client_id
    assert spec.secret_environment["RCLONE_DRIVE_CLIENT_SECRET"] == Secret("GOCSPX-s")
    assert "GOCSPX" not in " ".join(spec.arguments)
    assert "GOCSPX" not in repr(spec)
    assert store.client(google_account.id) == client


def test_without_own_client_nothing_is_passed(
    session: GoogleDriveAuthorization, runner: FakeProcessRunner
) -> None:
    start(session)
    spec = runner.last.spec
    assert "RCLONE_DRIVE_CLIENT_ID" not in spec.environment
    assert "RCLONE_DRIVE_CLIENT_SECRET" not in spec.secret_environment
