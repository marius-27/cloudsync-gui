"""Signing a OneDrive account in without a terminal (``--auth-files``).

The flow, confirmed with client v2.5.12:

1. ``onedrive --confdir D --auth-files URL_FILE:RESPONSE_FILE`` writes the
   Microsoft sign-in address to URL_FILE, prints "Waiting for --auth-files
   elements to be available" and waits.
2. The user signs in on that page in the browser. Microsoft then redirects
   to a blank page whose address contains a one-time code.
3. The user pastes that address; it is written to RESPONSE_FILE.
4. The client exchanges the code for a token, saves ``refresh_token`` in D,
   deletes both files and exits. A rejected code exits with status 1.

The user's password never passes through this application.
"""

import logging
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from cloudsync_gui.application.accounts import (
    AuthorizationResult,
    AuthorizationSession,
    ResultCallback,
    UrlCallback,
)
from cloudsync_gui.domain.models import CloudAccount
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_file,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputLine,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
)
from cloudsync_gui.infrastructure.providers.onedrive.commands import (
    OneDriveCommandBuilder,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    OneDriveConfig,
    OneDriveConfigStore,
)
from cloudsync_gui.infrastructure.providers.onedrive.instances import (
    InstanceFinder,
    running_instances,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import TOKEN_FILE_NAME

_log = logging.getLogger(__name__)

PREVIOUS_TOKEN_FILE_NAME = ".refresh_token.previous"
"""Where a renewed sign-in keeps the old token until the new one exists."""

SIGN_IN_DIR_NAME = ".sign-in"
"""Inside the account's config directory, so it shares its 0700 protection."""

URL_FILE_NAME = "auth-url"
RESPONSE_FILE_NAME = "response-url"

REDIRECT_URI = "https://login.microsoftonline.com/common/oauth2/nativeclient"
"""Where Microsoft sends the browser after the user has signed in."""

SIGN_IN_PAGE_PREFIX = "https://login.microsoftonline.com/"

WAITING_MESSAGE = "Waiting for --auth-files elements to be available"
"""Printed once the sign-in address has been written to the URL file."""

CANCEL_GRACE_PERIOD = 2.0
"""Seconds; the client is only waiting, so it has nothing to save."""

_REPORTED_LINE_LIMIT = 5


def parse_response_url(text: str) -> str:
    """Check that ``text`` is the address Microsoft redirected to.

    Raises:
        ValueError: With an explanation the user can act on.
    """
    candidate = text.strip()
    if any(character in candidate for character in "\r\n\0"):
        raise ValueError("Paste the address as a single line.")
    parts = urlsplit(candidate)
    if f"{parts.scheme}://{parts.netloc}{parts.path}".lower() != REDIRECT_URI:
        raise ValueError(
            "This is not the address Microsoft shows after signing in. Copy the "
            "full address from the browser's address bar after the sign-in."
        )
    query = parse_qs(parts.query)
    if "error" in query:
        description = query.get("error_description", query["error"])[0]
        raise ValueError(f"Microsoft reported a problem: {description}")
    if not query.get("code"):
        raise ValueError(
            "The address does not contain a sign-in code. Make sure you "
            "copied all of it."
        )
    return candidate


def explain_failure(lines: list[str]) -> str:
    """Turn the client's last messages into a short reason for the user."""
    for line in reversed(lines):
        if "AADSTS" in line:
            # Microsoft's error codes come with trace ids nobody needs to see.
            detail = line.split(" Trace ID:", 1)[0].strip()
            return f"Microsoft did not accept the sign-in. {detail}"
        if "invalid response uri" in line:
            return "The pasted address was not accepted. Please sign in again."
    if lines:
        return f"Signing in did not complete. {lines[-1]}"
    return "Signing in did not complete."


class OneDriveAuthorization(AuthorizationSession):
    """Runs the OneDrive client's file-based sign-in for one account."""

    def __init__(
        self,
        account: CloudAccount,
        *,
        runner: ProcessRunner,
        config_store: OneDriveConfigStore,
        executable: Path,
        renew: bool = False,
        find_instances: InstanceFinder = running_instances,
    ) -> None:
        """With ``renew``, sign in again even if a token exists, e.g. one the
        client reported as expired. The old token is set aside, not deleted,
        and comes back if the new sign-in does not succeed."""
        self._account = account
        self._renew = renew
        self._find_instances = find_instances
        self._runner = runner
        self._config_store = config_store
        self._builder = OneDriveCommandBuilder(executable)
        self._handle: ProcessHandle | None = None
        self._on_url: UrlCallback | None = None
        self._on_finished: ResultCallback | None = None
        self._url_shown = False
        self._cancelled = False
        self._messages: list[str] = []

    @property
    def needs_response(self) -> bool:
        return True

    @property
    def is_active(self) -> bool:
        return self._handle is not None

    @property
    def sign_in_dir(self) -> Path:
        return self._config_store.config_dir(self._account.id) / SIGN_IN_DIR_NAME

    def start(self, *, on_url: UrlCallback, on_finished: ResultCallback) -> None:
        if self.is_active:
            return
        try:
            # The client reads its config at start-up; without ours it would
            # fall back to defaults such as ~/OneDrive.
            written = self._config_store.write(
                self._account.id, OneDriveConfig.for_account(self._account)
            )
            own = written.config_dir.resolve()
            if any(i.config_dir.resolve() == own for i in self._find_instances()):
                on_finished(
                    AuthorizationResult.failure(
                        "A OneDrive client is running for this account. Stop "
                        "synchronizing it before signing in again."
                    )
                )
                return
            self._restore_previous_token()
            token = written.config_dir / TOKEN_FILE_NAME
            if token.exists() and not self._renew:
                on_finished(AuthorizationResult.success())
                return
            if token.exists():
                os.replace(token, self._previous_token)
            self._prepare_sign_in_dir()
            spec = self._builder.authorize(
                written.config_dir,
                self.sign_in_dir / URL_FILE_NAME,
                self.sign_in_dir / RESPONSE_FILE_NAME,
            )
        except (OSError, ValueError) as error:
            self._restore_previous_token()
            on_finished(
                AuthorizationResult.failure(f"Could not prepare the sign-in: {error}")
            )
            return

        self._on_url, self._on_finished = on_url, on_finished
        self._url_shown, self._cancelled, self._messages = False, False, []
        self._handle = self._runner.start(
            spec, on_output=self._on_output, on_finished=self._on_process_finished
        )

    def submit_response(self, response: str) -> None:
        if not self.is_active or not self._url_shown:
            raise ValueError("No sign-in is waiting for an answer.")
        address = parse_response_url(response)
        # Written under another name, then renamed: the client checks for the
        # file's existence and must never read it half-written.
        write_private_file(self.sign_in_dir / RESPONSE_FILE_NAME, address + "\n")

    def cancel(self) -> None:
        if self._handle is not None:
            self._cancelled = True
            self._handle.stop(grace_period=CANCEL_GRACE_PERIOD)

    @property
    def _previous_token(self) -> Path:
        directory = self._config_store.config_dir(self._account.id)
        return directory / PREVIOUS_TOKEN_FILE_NAME

    def _restore_previous_token(self) -> None:
        """Put a set-aside token back, unless a new one replaced it."""
        token = self._previous_token.with_name(TOKEN_FILE_NAME)
        if self._previous_token.exists() and not token.exists():
            os.replace(self._previous_token, token)
        else:
            self._previous_token.unlink(missing_ok=True)

    def _prepare_sign_in_dir(self) -> None:
        directory = self.sign_in_dir
        make_private_directory(directory, private_from=directory.parent)
        # A file left over from an interrupted attempt would be read as the
        # answer to this one.
        self._remove_sign_in_files()

    def _remove_sign_in_files(self) -> None:
        for name in (URL_FILE_NAME, RESPONSE_FILE_NAME, f".{RESPONSE_FILE_NAME}.tmp"):
            (self.sign_in_dir / name).unlink(missing_ok=True)

    def _on_output(self, line: OutputLine) -> None:
        text = line.text.strip()
        if not text:
            return
        if WAITING_MESSAGE in text and not self._url_shown:
            self._show_url()
            return
        self._messages = [*self._messages, text][-_REPORTED_LINE_LIMIT:]

    def _show_url(self) -> None:
        try:
            url = (self.sign_in_dir / URL_FILE_NAME).read_text().strip()
        except OSError:
            url = ""
        if not url.startswith(SIGN_IN_PAGE_PREFIX):
            self._messages.append("The OneDrive client did not provide a sign-in page.")
            self.cancel()
            return
        self._url_shown = True
        if self._on_url is not None:
            self._on_url(url)

    def _on_process_finished(self, result: ProcessResult) -> None:
        self._handle = None
        try:
            self._remove_sign_in_files()
            self.sign_in_dir.rmdir()
        except OSError:
            pass  # Leftovers are cleared at the next attempt.

        token = self._config_store.config_dir(self._account.id) / TOKEN_FILE_NAME
        if token.exists():
            self._previous_token.unlink(missing_ok=True)
            outcome = AuthorizationResult.success()
        elif self._cancelled and self._url_shown:
            outcome = AuthorizationResult.failure("Sign-in was cancelled.")
        elif result.exit_status is ExitStatus.FAILED_TO_START:
            outcome = AuthorizationResult.failure(
                "The OneDrive client could not be started."
            )
        else:
            outcome = AuthorizationResult.failure(explain_failure(self._messages))

        if not outcome.signed_in:
            try:
                self._restore_previous_token()
            except OSError:
                _log.warning("Could not restore the previous OneDrive sign-in")
        _log.info(
            "OneDrive sign-in for %s: %s",
            self._account.id,
            "signed in" if outcome.signed_in else outcome.message,
        )
        callback, self._on_finished, self._on_url = self._on_finished, None, None
        if callback is not None:
            callback(outcome)
