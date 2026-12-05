"""OneDrive sign-in driven by a fake process runner: no client is started."""

from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.application.accounts import AuthorizationResult
from cloudsync_gui.domain.models import AccountId, CloudAccount
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    FORBIDDEN_OPTIONS,
    REDIRECT_URI,
    TOKEN_FILE_NAME,
    OneDriveAuthorization,
    OneDriveCommandBuilder,
    OneDriveConfigStore,
    parse_response_url,
)
from cloudsync_gui.infrastructure.providers.onedrive.authorization import (
    RESPONSE_FILE_NAME,
    URL_FILE_NAME,
    WAITING_MESSAGE,
    explain_failure,
)
from tests.fakes import FakeProcessRunner, FakeRun

EXECUTABLE = Path("/usr/bin/onedrive")
SIGN_IN_PAGE = (
    "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=x"
)
GOOD_RESPONSE = f"{REDIRECT_URI}?code=M.C123-abc"


class Recorder:
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.results: list[AuthorizationResult] = []

    def url(self, url: str) -> None:
        self.urls.append(url)

    def finished(self, result: AuthorizationResult) -> None:
        self.results.append(result)


@pytest.fixture
def runner() -> FakeProcessRunner:
    return FakeProcessRunner()


@pytest.fixture
def store(tmp_path: Path) -> OneDriveConfigStore:
    return OneDriveConfigStore(tmp_path / "config")


@pytest.fixture
def session(
    onedrive_account: CloudAccount,
    runner: FakeProcessRunner,
    store: OneDriveConfigStore,
) -> OneDriveAuthorization:
    return OneDriveAuthorization(
        onedrive_account, runner=runner, config_store=store, executable=EXECUTABLE
    )


def start(session: OneDriveAuthorization) -> Recorder:
    recorder = Recorder()
    session.start(on_url=recorder.url, on_finished=recorder.finished)
    return recorder


def client_offers_page(session: OneDriveAuthorization, run: FakeRun) -> None:
    """What the real client does first: write the address, then say so."""
    (session.sign_in_dir / URL_FILE_NAME).write_text(SIGN_IN_PAGE + "\n")
    run.emit(f"Client requires authentication before proceeding. {WAITING_MESSAGE}.")


# --- the pasted address --------------------------------------------------


def test_response_url_with_code_is_accepted() -> None:
    assert parse_response_url(f"  {GOOD_RESPONSE}\n") == GOOD_RESPONSE


@pytest.mark.parametrize(
    "text",
    [
        "",
        "hello",
        f"{SIGN_IN_PAGE}&code=x",
        "https://evil.example/common/oauth2/nativeclient?code=x",
        "http://login.microsoftonline.com/common/oauth2/nativeclient?code=x",
        f"{REDIRECT_URI}",
        f"{REDIRECT_URI}?code=",
        f"{REDIRECT_URI}?code=a\nb",
    ],
)
def test_other_addresses_are_rejected(text: str) -> None:
    with pytest.raises(ValueError):
        parse_response_url(text)


def test_error_reported_by_microsoft_is_explained() -> None:
    text = f"{REDIRECT_URI}?error=access_denied&error_description=User+declined"
    with pytest.raises(ValueError, match="User declined"):
        parse_response_url(text)


# --- the command -----------------------------------------------------------


def test_authorize_command_uses_auth_files_and_own_confdir(tmp_path: Path) -> None:
    spec = OneDriveCommandBuilder(EXECUTABLE).authorize(
        tmp_path / "conf", tmp_path / "url", tmp_path / "response"
    )
    assert spec.arguments == (
        "--confdir",
        str(tmp_path / "conf"),
        "--disable-notifications",
        "--auth-files",
        f"{tmp_path / 'url'}:{tmp_path / 'response'}",
    )
    assert not FORBIDDEN_OPTIONS.intersection(spec.arguments)
    assert "--sync" not in spec.arguments
    assert "--monitor" not in spec.arguments


@pytest.mark.parametrize("bad", [Path("relative"), Path("/tmp/a:b")])
def test_authorize_rejects_unusable_file_paths(bad: Path) -> None:
    with pytest.raises(ValueError):
        OneDriveCommandBuilder(EXECUTABLE).authorize(Path("/c"), bad, Path("/r"))


# --- the session -----------------------------------------------------------


def test_start_writes_config_and_runs_the_client(
    session: OneDriveAuthorization,
    runner: FakeProcessRunner,
    store: OneDriveConfigStore,
) -> None:
    start(session)
    assert session.is_active
    assert session.needs_response
    config_dir = store.config_dir(AccountId("onedrive-personal"))
    assert (config_dir / "config").exists()
    assert "--auth-files" in runner.last.spec.arguments
    assert session.sign_in_dir.parent == config_dir
    assert session.sign_in_dir.stat().st_mode & 0o777 == 0o700


def test_sign_in_page_is_reported_once_the_client_offers_it(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    assert recorder.urls == []
    client_offers_page(session, runner.last)
    assert recorder.urls == [SIGN_IN_PAGE]


def test_full_sign_in(
    session: OneDriveAuthorization,
    runner: FakeProcessRunner,
    store: OneDriveConfigStore,
) -> None:
    recorder = start(session)
    client_offers_page(session, runner.last)

    session.submit_response(GOOD_RESPONSE)
    response_file = session.sign_in_dir / RESPONSE_FILE_NAME
    assert response_file.read_text() == GOOD_RESPONSE + "\n"
    assert response_file.stat().st_mode & 0o777 == 0o600

    (session.sign_in_dir.parent / TOKEN_FILE_NAME).write_text("token")
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))

    assert recorder.results == [AuthorizationResult.success()]
    assert not session.is_active
    assert not session.sign_in_dir.exists()


def test_success_is_judged_by_the_token_not_the_exit_code(
    session: OneDriveAuthorization,
    runner: FakeProcessRunner,
    store: OneDriveConfigStore,
) -> None:
    recorder = start(session)
    client_offers_page(session, runner.last)
    session.submit_response(GOOD_RESPONSE)
    (session.sign_in_dir.parent / TOKEN_FILE_NAME).write_text("token")
    # Without --sync or --monitor the client may complain and exit with 1.
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    assert recorder.results[0].signed_in


def test_rejected_code_is_explained_without_trace_ids(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    client_offers_page(session, runner.last)
    session.submit_response(GOOD_RESPONSE)
    runner.last.emit(
        "AADSTS70000: The provided grant has expired. Trace ID: 1 Correlation ID: 2",
        OutputStream.STDERR,
    )
    runner.last.emit("ERROR: You will need to issue a --reauth")
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))

    (result,) = recorder.results
    assert not result.signed_in
    assert result.message is not None
    assert "AADSTS70000: The provided grant has expired." in result.message
    assert "Trace ID" not in result.message


def test_already_signed_in_account_finishes_without_a_process(
    session: OneDriveAuthorization,
    runner: FakeProcessRunner,
    store: OneDriveConfigStore,
) -> None:
    config_dir = session.sign_in_dir.parent
    config_dir.mkdir(parents=True)
    (config_dir / TOKEN_FILE_NAME).write_text("token")
    recorder = start(session)
    assert recorder.results == [AuthorizationResult.success()]
    assert runner.runs == []


def test_stale_files_from_an_interrupted_attempt_are_removed(
    session: OneDriveAuthorization,
    runner: FakeProcessRunner,
    store: OneDriveConfigStore,
) -> None:
    session.sign_in_dir.mkdir(parents=True)
    (session.sign_in_dir / RESPONSE_FILE_NAME).write_text("old answer")
    start(session)
    assert not (session.sign_in_dir / RESPONSE_FILE_NAME).exists()


def test_answer_before_the_page_is_known_is_refused(
    session: OneDriveAuthorization,
) -> None:
    start(session)
    with pytest.raises(ValueError, match="No sign-in is waiting"):
        session.submit_response(GOOD_RESPONSE)


def test_invalid_answer_is_not_handed_to_the_client(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    start(session)
    client_offers_page(session, runner.last)
    with pytest.raises(ValueError):
        session.submit_response("https://example.com/?code=1")
    assert not (session.sign_in_dir / RESPONSE_FILE_NAME).exists()
    assert session.is_active


def test_cancel_stops_the_client_and_reports_it(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    client_offers_page(session, runner.last)
    session.cancel()
    assert runner.last.handle.stop_requests
    runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert recorder.results == [AuthorizationResult.failure("Sign-in was cancelled.")]


def test_missing_sign_in_page_fails_instead_of_waiting_forever(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    runner.last.emit(WAITING_MESSAGE)
    assert recorder.urls == []
    assert runner.last.handle.stop_requests
    runner.last.finish(ProcessResult(exit_status=ExitStatus.STOPPED))
    assert "did not provide a sign-in page" in (recorder.results[0].message or "")


def test_client_that_cannot_start_is_reported(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    recorder = start(session)
    runner.last.finish(ProcessResult(exit_status=ExitStatus.FAILED_TO_START))
    assert recorder.results == [
        AuthorizationResult.failure("The OneDrive client could not be started.")
    ]


def test_session_can_be_retried_after_a_failure(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    first = start(session)
    runner.last.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1))
    second = start(session)
    assert len(runner.runs) == 2
    assert len(first.results) == 1
    assert second.results == []


def test_start_while_active_does_nothing(
    session: OneDriveAuthorization, runner: FakeProcessRunner
) -> None:
    start(session)
    start(session)
    assert len(runner.runs) == 1


def test_remote_sub_folder_fails_cleanly(
    runner: FakeProcessRunner,
    store: OneDriveConfigStore,
    onedrive_account: CloudAccount,
) -> None:
    account = replace(
        onedrive_account,
        sync_target=replace(
            onedrive_account.sync_target, remote_path=PurePosixPath("/Docs")
        ),
    )
    session = OneDriveAuthorization(
        account, runner=runner, config_store=store, executable=EXECUTABLE
    )
    recorder = start(session)
    assert not recorder.results[0].signed_in
    assert runner.runs == []


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ([], "Signing in did not complete."),
        (["Cannot reach Microsoft"], "Signing in did not complete. Cannot reach"),
        (["An empty or invalid response uri was entered"], "not accepted"),
    ],
)
def test_failure_explanations(lines: list[str], expected: str) -> None:
    assert expected in explain_failure(lines)
