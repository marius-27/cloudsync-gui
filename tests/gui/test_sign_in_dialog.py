"""SignInDialog against a scripted session: no engine, no browser."""

import pytest
from pytestqt.qtbot import QtBot

from cloudsync_gui.application.accounts import (
    AuthorizationResult,
    AuthorizationSession,
    ResultCallback,
    UrlCallback,
)
from cloudsync_gui.presentation.dialogs import SignInDialog

PAGE = "https://login.example/sign-in"


class ScriptedSession(AuthorizationSession):
    """Lets the test decide when the page is known and how the attempt ends."""

    def __init__(self, *, needs_response: bool = True) -> None:
        self._needs_response = needs_response
        self.active = False
        self.starts = 0
        self.cancels = 0
        self.responses: list[str] = []
        self.on_url: UrlCallback | None = None
        self.on_finished: ResultCallback | None = None
        self.reject_responses = False

    @property
    def needs_response(self) -> bool:
        return self._needs_response

    @property
    def is_active(self) -> bool:
        return self.active

    def start(self, *, on_url: UrlCallback, on_finished: ResultCallback) -> None:
        self.starts += 1
        self.active = True
        self.on_url, self.on_finished = on_url, on_finished

    def submit_response(self, response: str) -> None:
        if self.reject_responses:
            raise ValueError("Not the right address.")
        self.responses.append(response)

    def cancel(self) -> None:
        self.cancels += 1

    def offer_page(self) -> None:
        assert self.on_url is not None
        self.on_url(PAGE)

    def finish(self, result: AuthorizationResult) -> None:
        self.active = False
        assert self.on_finished is not None
        self.on_finished(result)


@pytest.fixture
def session() -> ScriptedSession:
    return ScriptedSession()


@pytest.fixture
def opened() -> list[str]:
    return []


@pytest.fixture
def dialog(qtbot: QtBot, session: ScriptedSession, opened: list[str]) -> SignInDialog:
    def open_url(url: str) -> bool:
        opened.append(url)
        return True

    dialog = SignInDialog(
        session, account_name="Personal", service_name="OneDrive", open_url=open_url
    )
    qtbot.addWidget(dialog)
    qtbot.waitUntil(lambda: session.starts == 1)
    return dialog


def test_buttons_wait_for_the_sign_in_page(
    dialog: SignInDialog, session: ScriptedSession, opened: list[str]
) -> None:
    assert not dialog._open_button.isEnabled()
    session.offer_page()
    assert dialog.sign_in_url == PAGE
    dialog._open_button.click()
    assert opened == [PAGE]


def test_finish_needs_a_pasted_address(
    dialog: SignInDialog, session: ScriptedSession
) -> None:
    session.offer_page()
    assert not dialog._finish_button.isEnabled()
    dialog._response.setText("https://login.example/done?code=1")
    assert dialog._finish_button.isEnabled()
    dialog._finish_button.click()
    assert session.responses == ["https://login.example/done?code=1"]
    assert not dialog._response.isEnabled()


def test_invalid_address_is_shown_and_can_be_corrected(
    dialog: SignInDialog, session: ScriptedSession
) -> None:
    session.offer_page()
    session.reject_responses = True
    dialog._response.setText("wrong")
    dialog._finish_button.click()
    assert not dialog._error.isHidden()
    assert dialog._error.text() == "Not the right address."
    assert dialog._response.isEnabled()


def test_success_accepts_the_dialog(
    dialog: SignInDialog, session: ScriptedSession
) -> None:
    session.offer_page()
    session.finish(AuthorizationResult.success())
    assert dialog.result() == SignInDialog.DialogCode.Accepted
    assert dialog.result_of_sign_in == AuthorizationResult.success()


def test_failure_is_explained_and_can_be_retried(
    dialog: SignInDialog, session: ScriptedSession
) -> None:
    session.offer_page()
    session.finish(AuthorizationResult.failure("Code expired."))
    assert dialog._error.text() == "Code expired."
    assert not dialog._retry_button.isHidden()
    assert not dialog._open_button.isEnabled()

    dialog._retry_button.click()
    assert session.starts == 2
    assert dialog._error.isHidden()
    assert dialog._retry_button.isHidden()


def test_cancel_stops_the_session_and_ignores_late_reports(
    dialog: SignInDialog, session: ScriptedSession
) -> None:
    session.offer_page()
    dialog.reject()
    assert session.cancels == 1
    session.finish(AuthorizationResult.failure("Sign-in was cancelled."))
    assert dialog.result_of_sign_in is None


def test_session_without_pasting_hides_the_address_field(qtbot: QtBot) -> None:
    session = ScriptedSession(needs_response=False)
    dialog = SignInDialog(session, account_name="Work", service_name="Google Drive")
    qtbot.addWidget(dialog)
    assert dialog._response.isHidden()
    assert dialog._finish_button.isHidden()
    assert "continues by itself" in dialog._step_two.text()


def test_already_signed_in_closes_from_its_own_event_loop(qtbot: QtBot) -> None:
    class SignedIn(ScriptedSession):
        def start(self, *, on_url: UrlCallback, on_finished: ResultCallback) -> None:
            on_finished(AuthorizationResult.success())

    dialog = SignInDialog(SignedIn(), account_name="Work", service_name="OneDrive")
    qtbot.addWidget(dialog)
    # exec() returns instead of staying open on an already finished attempt.
    assert dialog.exec() == SignInDialog.DialogCode.Accepted
