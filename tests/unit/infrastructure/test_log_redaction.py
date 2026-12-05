"""No credential ever reaches a log, whatever shape it has or path it takes."""

import io
import json
import logging
import stat
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import AccountId, CredentialKey, CredentialKind, Secret
from cloudsync_gui.infrastructure.credentials import KeyringCredentialStore
from cloudsync_gui.infrastructure.logs import (
    LOGGER_NAME,
    configure_logging,
    forget_known_secrets,
    redact,
    remember_secret,
)
from cloudsync_gui.infrastructure.processes import (
    ProcessResult,
    ProcessSpec,
    QtProcessRunner,
)
from tests.integration.test_qt_process_runner import wait_until
from tests.unit.infrastructure.test_keyring_store import DictBackend


@pytest.fixture(autouse=True)
def no_known_secrets() -> Iterator[None]:
    forget_known_secrets()
    yield
    forget_known_secrets()


@pytest.fixture
def log_file(tmp_path: Path) -> Iterator[Path]:
    path = tmp_path / "logs" / "cloudsync-gui.log"
    configure_logging(path, level=logging.DEBUG, stream=io.StringIO())
    yield path
    for handler in list(logging.getLogger(LOGGER_NAME).handlers):
        logging.getLogger(LOGGER_NAME).removeHandler(handler)
        handler.close()


def written(path: Path) -> str:
    for handler in logging.getLogger(LOGGER_NAME).handlers:
        handler.flush()
    return path.read_text(encoding="utf-8")


# --- the redactor ---------------------------------------------------------------

SECRETS = {
    "rclone token line": (
        'token = {"access_token":"ya29.a0AfH6SM","token_type":"Bearer",'
        '"refresh_token":"1//0gRefresh-x","expiry":"2026-11-25T10:00:00Z"}',
        ["ya29.a0AfH6SM", "1//0gRefresh-x"],
    ),
    "JSON dump": ('{"client_secret": "s3cr3t-value"}', ["s3cr3t-value"]),
    "Microsoft redirect": (
        "https://login.microsoftonline.com/common/oauth2/nativeclient"
        "?code=M.C507_BAY.2.U.3f8a-b&state=xyz",
        ["M.C507_BAY.2.U.3f8a-b"],
    ),
    "Microsoft refresh token": ("refresh M.R3_BAY.-CRx!9*z$", ["M.R3_BAY.-CRx!9*z$"]),
    "Google client secret": ("using GOCSPX-AbC_dEf-123 now", ["GOCSPX-AbC_dEf-123"]),
    "access token alone": ("got ya29.Gl0-xyz.abc back", ["ya29.Gl0-xyz.abc"]),
    "environment": (
        "RCLONE_CONFIG_PASS=Zx9-qwerty RCLONE_DRIVE_CLIENT_SECRET=abc123def",
        ["Zx9-qwerty", "abc123def"],
    ),
    "Bearer header": ("Authorization: Bearer EwB4A8l6BAAU.abc+/=", ["EwB4A8l6BAAU"]),
    "JWT": ("id eyJhbGciOi.eyJzdWIiOi.SflKxwRJSM done", ["eyJhbGciOi.eyJzdWIiOi"]),
    "password field": ("password: 'hunter2hunter2'", ["hunter2hunter2"]),
    "Microsoft access token": ("Ew" + "A" * 80, ["Ew" + "A" * 80]),
}


@pytest.mark.parametrize("case", SECRETS)
def test_every_credential_shape_is_masked(case: str) -> None:
    text, secrets = SECRETS[case]
    result = redact(text)
    for secret in secrets:
        assert secret not in result
    assert "***" in result


@pytest.mark.parametrize(
    "text",
    [
        "The OneDrive client exited with code 1.",
        "Downloading file: Documents/token notes.txt ... done",
        "Sync with Microsoft OneDrive is complete",
        "Starting /usr/bin/rclone --config /home/u/.config/x/rclone.conf about gdrive:",
        "https://login.microsoftonline.com/common/oauth2/v2.0/authorize?client_id=d50c",
        "Account google_drive-1a2b3c removed; its local files were kept",
    ],
)
def test_ordinary_text_is_left_alone(text: str) -> None:
    assert redact(text) == text


def test_known_values_are_masked_whatever_their_shape() -> None:
    password = "kT3vQ9xZpL0aWm-randomish_value"
    assert redact(f"pass is {password}") == f"pass is {password}"
    remember_secret(password)
    assert redact(f"pass is {password}!") == "pass is ***!"


def test_very_short_values_are_not_remembered() -> None:
    remember_secret("ab")
    assert redact("a tab b") == "a tab b"


def test_keyring_secrets_are_remembered() -> None:
    store = KeyringCredentialStore(DictBackend)
    key = CredentialKey(AccountId("acc"), CredentialKind.RCLONE_CONFIG_PASSWORD)
    store.set(key, Secret("Random-Password-123"))
    assert redact("decrypting with Random-Password-123") == "decrypting with ***"


# --- the log --------------------------------------------------------------------


def test_arguments_exceptions_and_secret_objects_are_masked(log_file: Path) -> None:
    log = logging.getLogger(f"{LOGGER_NAME}.test")
    log.info("token is %s", "ya29.FROM-ARGUMENT")
    log.info("secret object: %s / %r", Secret("plain-value"), Secret("plain-value"))
    try:
        raise ValueError("bad response ?code=M.C1_SECRET-CODE")
    except ValueError:
        log.exception("sign-in failed for %s", "GOCSPX-IN-EXCEPTION")
    text = written(log_file)
    for secret in (
        "ya29.FROM-ARGUMENT",
        "plain-value",
        "M.C1_SECRET-CODE",
        "GOCSPX-IN",
    ):
        assert secret not in text
    assert "ValueError" in text
    assert "sign-in failed" in text


def test_log_file_is_private(log_file: Path) -> None:
    logging.getLogger(LOGGER_NAME).info("hello")
    written(log_file)
    assert stat.S_IMODE(log_file.stat().st_mode) == 0o600
    assert stat.S_IMODE(log_file.parent.stat().st_mode) == 0o700


def test_configuring_twice_does_not_duplicate_lines(log_file: Path) -> None:
    configure_logging(log_file, stream=io.StringIO())
    logging.getLogger(LOGGER_NAME).info("once")
    assert written(log_file).count("once") == 1


def test_structured_records_are_single_lines_and_redact_context(log_file: Path) -> None:
    remember_secret("context-secret-value")
    log = logging.getLogger(f"{LOGGER_NAME}.test")
    try:
        raise ValueError("password=context-secret-value")
    except ValueError:
        log.exception(
            "sync failed\nagain: %s",
            "context-secret-value",
            extra={
                "event": "sync.failed",
                "account_id": "context-secret-value",
                "provider": "google_drive",
                "unapproved": "context-secret-value",
            },
        )
    text = written(log_file)
    lines = text.splitlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["timestamp"].endswith("+00:00")
    assert entry["level"] == "ERROR"
    assert entry["logger"] == f"{LOGGER_NAME}.test"
    assert entry["message"] == "sync failed\nagain: ***"
    assert entry["event"] == "sync.failed"
    assert entry["account_id"] == "***"
    assert entry["provider"] == "google_drive"
    assert "ValueError" in entry["exception"]
    assert "unapproved" not in entry
    assert "context-secret-value" not in text


def test_engine_commands_are_logged_without_secrets(
    qapp: QCoreApplication, log_file: Path
) -> None:
    results: list[ProcessResult] = []
    QtProcessRunner().start(
        ProcessSpec(
            program=Path(sys.executable),
            arguments=(
                "-c",
                "import sys; print('error: token=1//0gLEAKED', file=sys.stderr); "
                "sys.exit(3)",
                "client_secret=GOCSPX-ARGV",
            ),
            secret_environment={"RCLONE_CONFIG_PASS": Secret("env-password")},
        ),
        on_finished=results.append,
    )
    wait_until(lambda: bool(results))
    text = written(log_file)
    assert "Starting" in text
    assert "exit code 3" in text
    for secret in ("GOCSPX-ARGV", "1//0gLEAKED", "env-password"):
        assert secret not in text
