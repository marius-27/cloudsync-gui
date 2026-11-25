"""Signing a Google Drive account in with ``rclone authorize``.

The flow, observed with rclone v1.76.0:

1. ``rclone authorize drive <options> --auth-no-open-browser`` starts a
   small web server on 127.0.0.1:53682 and logs (on stderr) "Please go to
   the following link: http://127.0.0.1:53682/auth?state=…".
2. That page redirects to Google with the requested scope. After the user
   has allowed access, Google sends the browser back to the local server.
3. rclone prints the token on stdout between "Paste the following into
   your remote machine --->" and "<---End paste", then exits with 0.
4. If the port is taken (another sign-in is waiting) it exits at once with
   "address already in use".

The application then stores the token in the account's own rclone.conf.
Nothing has to be pasted, and the password never passes through here.
"""

import base64
import binascii
import json
import logging
import re
from pathlib import Path

from cloudsync_gui.application.accounts import (
    AuthorizationResult,
    AuthorizationSession,
    ResultCallback,
    UrlCallback,
)
from cloudsync_gui.domain.models import CloudAccount
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputLine,
    OutputStream,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
)
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    GoogleDriveCommandBuilder,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    RcloneConfigStore,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import settings_for

_log = logging.getLogger(__name__)

TOKEN_START = "Paste the following into your remote machine --->"
TOKEN_END = "<---End paste"

CANCEL_GRACE_PERIOD = 2.0
_REPORTED_LINE_LIMIT = 5
_LOG_PREFIX = re.compile(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d (?:[A-Z]+: )?")
# The page rclone serves locally: only this address is offered to the user.
_LINK = re.compile(r"(http://127\.0\.0\.1:53682/auth\?state=[A-Za-z0-9_-]+)")


def parse_token(text: str) -> str:
    """The OAuth token rclone printed, as compact one-line JSON.

    rclone prints the token JSON itself, or, when a backend returns more
    settings, a base64 blob of them with the token under ``"token"``.

    Raises:
        ValueError: The text holds no usable token.
    """
    candidate = text.strip()
    try:
        value = json.loads(candidate)
    except json.JSONDecodeError:
        try:
            padded = candidate + "=" * (-len(candidate) % 4)
            value = json.loads(base64.urlsafe_b64decode(padded))
        except (binascii.Error, ValueError, UnicodeDecodeError) as error:
            raise ValueError("rclone returned an unreadable token") from error
        if isinstance(value, dict) and isinstance(value.get("token"), str):
            return parse_token(value["token"])

    if not isinstance(value, dict) or not isinstance(value.get("access_token"), str):
        raise ValueError("rclone returned something that is not a token")
    return json.dumps(value, separators=(",", ":"))


def explain_failure(lines: list[str]) -> str:
    """Turn rclone's last log messages into a short reason for the user."""
    for line in reversed(lines):
        if "address already in use" in line:
            return (
                "Another Google sign-in is already waiting (port 53682 is in "
                "use). Finish or close it, then try again."
            )
    if lines:
        return f"Signing in did not complete. {lines[-1]}"
    return "Signing in did not complete."


class GoogleDriveAuthorization(AuthorizationSession):
    """Runs ``rclone authorize`` for one account and stores the token."""

    def __init__(
        self,
        account: CloudAccount,
        *,
        runner: ProcessRunner,
        config_store: RcloneConfigStore,
        executable: Path,
        renew: bool = False,
    ) -> None:
        """With ``renew``, sign in again even if a token exists. The old token
        stays in place until a new one has been obtained."""
        self._account = account
        self._renew = renew
        self._runner = runner
        self._config_store = config_store
        self._builder = GoogleDriveCommandBuilder(executable)
        self._handle: ProcessHandle | None = None
        self._on_url: UrlCallback | None = None
        self._on_finished: ResultCallback | None = None
        self._url_shown = False
        self._cancelled = False
        self._in_token = False
        self._token_lines: list[str] = []
        self._messages: list[str] = []

    @property
    def needs_response(self) -> bool:
        return False

    @property
    def is_active(self) -> bool:
        return self._handle is not None

    def start(self, *, on_url: UrlCallback, on_finished: ResultCallback) -> None:
        if self.is_active:
            return
        try:
            # rclone signs in with the client the account will use, so the
            # stored one (if any) has to travel in the authorize options.
            settings = settings_for(
                self._account, self._config_store.client(self._account.id)
            )
            self._config_store.write(self._account.id, settings)
            if not self._renew and self._config_store.has_token(self._account.id):
                on_finished(AuthorizationResult.success())
                return
            spec = self._builder.authorize(
                self._config_store.files(self._account.id), settings
            )
        except (OSError, ValueError) as error:
            on_finished(
                AuthorizationResult.failure(f"Could not prepare the sign-in: {error}")
            )
            return

        self._on_url, self._on_finished = on_url, on_finished
        self._url_shown, self._cancelled, self._in_token = False, False, False
        self._token_lines, self._messages = [], []
        self._handle = self._runner.start(
            spec, on_output=self._on_output, on_finished=self._on_process_finished
        )

    def submit_response(self, response: str) -> None:
        raise ValueError("Google Drive sign-in finishes in the browser by itself.")

    def cancel(self) -> None:
        if self._handle is not None:
            self._cancelled = True
            self._handle.stop(grace_period=CANCEL_GRACE_PERIOD)

    def _on_output(self, line: OutputLine) -> None:
        text = line.text.strip()
        if line.stream is OutputStream.STDOUT:
            # The token is collected but never kept among the log messages.
            if text == TOKEN_START:
                self._in_token = True
            elif text == TOKEN_END:
                self._in_token = False
            elif self._in_token:
                self._token_lines.append(text)
            return
        if not text:
            return
        link = _LINK.search(text)
        if link is not None and not self._url_shown:
            self._url_shown = True
            if self._on_url is not None:
                self._on_url(link.group(1))
            return
        message = _LOG_PREFIX.sub("", text)
        self._messages = [*self._messages, message][-_REPORTED_LINE_LIMIT:]

    def _on_process_finished(self, result: ProcessResult) -> None:
        self._handle = None
        token_text = "".join(self._token_lines)
        self._token_lines = []

        if result.succeeded and token_text:
            outcome = self._store(token_text)
        elif self._cancelled:
            outcome = AuthorizationResult.failure("Sign-in was cancelled.")
        elif result.exit_status is ExitStatus.FAILED_TO_START:
            outcome = AuthorizationResult.failure("rclone could not be started.")
        else:
            outcome = AuthorizationResult.failure(explain_failure(self._messages))

        _log.info(
            "Google Drive sign-in for %s: %s",
            self._account.id,
            "signed in" if outcome.signed_in else outcome.message,
        )
        callback, self._on_finished, self._on_url = self._on_finished, None, None
        if callback is not None:
            callback(outcome)

    def _store(self, token_text: str) -> AuthorizationResult:
        try:
            self._config_store.save_token(self._account.id, parse_token(token_text))
        except (OSError, ValueError) as error:
            return AuthorizationResult.failure(
                f"Signed in, but the login could not be saved: {error}"
            )
        return AuthorizationResult.success()
