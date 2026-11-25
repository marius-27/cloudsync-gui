"""Google Drive sign-in with real processes, against a simulated rclone.

The script logs the local sign-in link like rclone v1.76.0, waits as if the
user were in the browser, then prints a token between rclone's markers. No
Google account is involved and no port is opened.
"""

import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.accounts import AuthorizationResult
from cloudsync_gui.domain.models import CloudAccount
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleDriveAuthorization,
    RcloneConfigStore,
)
from tests.integration.test_qt_process_runner import wait_until

SIMULATED_RCLONE = f"""#!{sys.executable}
import json, sys, time
assert sys.argv[1] == "--config" and "authorize" in sys.argv
print("2026/11/25 08:56:18 NOTICE: Please go to the following link: "
      "http://127.0.0.1:53682/auth?state=abc", file=sys.stderr, flush=True)
print("2026/11/25 08:56:18 NOTICE: Waiting for code...", file=sys.stderr, flush=True)
time.sleep(60 if sys.argv[0].endswith("slow-rclone") else 0.2)
print("Paste the following into your remote machine --->")
print(json.dumps({{"access_token": "a", "refresh_token": "r", "token_type": "Bearer"}}))
print("<---End paste")
"""


@pytest.fixture
def session(
    qapp: QCoreApplication, tmp_path: Path, google_account: CloudAccount
) -> tuple[GoogleDriveAuthorization, RcloneConfigStore]:
    rclone = tmp_path / "rclone"
    rclone.write_text(SIMULATED_RCLONE)
    rclone.chmod(0o755)
    store = RcloneConfigStore(
        tmp_path / "config", tmp_path / "state", tmp_path / "cache"
    )
    authorization = GoogleDriveAuthorization(
        google_account, runner=QtProcessRunner(), config_store=store, executable=rclone
    )
    return authorization, store


def test_sign_in_stores_the_token_in_the_accounts_own_file(
    session: tuple[GoogleDriveAuthorization, RcloneConfigStore],
    google_account: CloudAccount,
) -> None:
    authorization, store = session
    urls: list[str] = []
    results: list[AuthorizationResult] = []
    authorization.start(on_url=urls.append, on_finished=results.append)
    wait_until(lambda: bool(results))

    assert urls == ["http://127.0.0.1:53682/auth?state=abc"]
    assert results == [AuthorizationResult.success()]
    assert store.has_token(google_account.id)
    text = store.config_file(google_account.id).read_text()
    assert '"access_token":"a"' in text


def test_cancel_stops_rclone_while_it_waits_for_the_browser(
    qapp: QCoreApplication, tmp_path: Path, google_account: CloudAccount
) -> None:
    rclone = tmp_path / "slow-rclone"
    rclone.write_text(SIMULATED_RCLONE)
    rclone.chmod(0o755)
    store = RcloneConfigStore(
        tmp_path / "config", tmp_path / "state", tmp_path / "cache"
    )
    authorization = GoogleDriveAuthorization(
        google_account, runner=QtProcessRunner(), config_store=store, executable=rclone
    )
    urls: list[str] = []
    results: list[AuthorizationResult] = []
    authorization.start(on_url=urls.append, on_finished=results.append)
    wait_until(lambda: bool(urls))
    authorization.cancel()
    wait_until(lambda: bool(results))
    assert results == [AuthorizationResult.failure("Sign-in was cancelled.")]
    assert not store.has_token(google_account.id)
