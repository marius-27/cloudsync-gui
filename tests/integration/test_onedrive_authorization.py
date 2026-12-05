"""OneDrive sign-in with real processes, against a simulated OneDrive client.

The script reproduces what client v2.5.12 was observed to do with
``--auth-files``: write the sign-in address, announce it, wait for the
response file, then save a token (or report a rejected code), delete both
files and exit. No Microsoft account is involved.
"""

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.accounts import AuthorizationResult
from cloudsync_gui.domain.models import CloudAccount
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.onedrive import (
    REDIRECT_URI,
    TOKEN_FILE_NAME,
    OneDriveAuthorization,
    OneDriveConfigStore,
)
from tests.integration.test_qt_process_runner import wait_until

SIMULATED_CLIENT = f"""#!{sys.executable}
import os, sys, time
arguments = sys.argv[1:]
assert arguments[0] == "--confdir"
confdir = arguments[1]
url_file, response_file = arguments[arguments.index("--auth-files") + 1].split(":")
with open(url_file, "w") as file:
    file.write("https://login.microsoftonline.com/common/oauth2/v2.0/authorize?x=1")
print("Client requires authentication before proceeding. "
      "Waiting for --auth-files elements to be available.", flush=True)
while not os.path.exists(response_file):
    time.sleep(0.02)
response = open(response_file).read().strip()
os.remove(url_file)
os.remove(response_file)
if "code=GOOD" in response:
    with open(os.path.join(confdir, "refresh_token"), "w") as file:
        file.write("token")
    sys.exit(0)
print("AADSTS70000: The provided grant has expired. Trace ID: 1", file=sys.stderr)
sys.exit(1)
"""


@pytest.fixture
def session(
    qapp: QCoreApplication, tmp_path: Path, onedrive_account: CloudAccount
) -> OneDriveAuthorization:
    client = tmp_path / "onedrive"
    client.write_text(SIMULATED_CLIENT)
    client.chmod(0o755)
    return OneDriveAuthorization(
        onedrive_account,
        runner=QtProcessRunner(),
        config_store=OneDriveConfigStore(tmp_path / "config"),
        executable=client,
    )


def run_sign_in(session: OneDriveAuthorization, response: str) -> AuthorizationResult:
    urls: list[str] = []
    results: list[AuthorizationResult] = []
    session.start(on_url=urls.append, on_finished=results.append)
    wait_until(lambda: bool(urls))
    session.submit_response(response)
    wait_until(lambda: bool(results))
    return results[0]


def test_accepted_code_signs_the_account_in(session: OneDriveAuthorization) -> None:
    result = run_sign_in(session, f"{REDIRECT_URI}?code=GOOD")
    assert result.signed_in
    assert (session.sign_in_dir.parent / TOKEN_FILE_NAME).exists()
    assert not session.sign_in_dir.exists()


def test_rejected_code_is_explained(session: OneDriveAuthorization) -> None:
    result = run_sign_in(session, f"{REDIRECT_URI}?code=EXPIRED")
    assert not result.signed_in
    assert "The provided grant has expired." in (result.message or "")
    assert not (session.sign_in_dir.parent / TOKEN_FILE_NAME).exists()


def test_cancel_stops_the_waiting_client(session: OneDriveAuthorization) -> None:
    urls: list[str] = []
    results: list[AuthorizationResult] = []
    session.start(on_url=urls.append, on_finished=results.append)
    wait_until(lambda: bool(urls))
    session.cancel()
    wait_until(lambda: bool(results))
    assert results == [AuthorizationResult.failure("Sign-in was cancelled.")]
    assert not session.is_active
