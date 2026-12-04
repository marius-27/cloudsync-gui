"""The whole application, asked to end by the system, stops like Quit (D36).

The real application runs in its own process with its own settings, a
OneDrive account that synchronizes continuously and a script in place of
the client. The script notes the signals it gets and, like the client,
needs a moment to finish its transfer before it exits.
"""

import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncTarget,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.infrastructure.providers.onedrive import (
    TOKEN_FILE_NAME,
    OneDriveConfig,
    OneDriveConfigStore,
)
from tests.onedrive_database import create_client_database

CLIENT = """#!{python}
import signal, sys, time
if "--version" in sys.argv:
    print("onedrive v2.5.12")
    sys.exit(0)
def stop(signum, frame):
    open({events!r}, "a").write(f"signal {{signum}}\\n")
    time.sleep(1)
    print("Aborting further file upload due to application exit request", flush=True)
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
if "--monitor" in sys.argv:
    open({events!r}, "a").write("monitor\\n")
print("Starting a sync with Microsoft OneDrive", flush=True)
print("Sync with Microsoft OneDrive is complete", flush=True)
while "--monitor" in sys.argv:
    time.sleep(0.1)
"""

APPLICATION = "from cloudsync_gui.main import main; raise SystemExit(main())"


@dataclass
class World:
    environment: dict[str, str]
    events: Path

    def client_events(self) -> list[str]:
        return self.events.read_text().splitlines() if self.events.exists() else []


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    environment = dict(os.environ, QT_QPA_PLATFORM="offscreen")
    for variable, name in (
        ("HOME", "home"),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_CACHE_HOME", "cache"),
    ):
        (tmp_path / name).mkdir()
        environment[variable] = str(tmp_path / name)
    events = tmp_path / "client-events.txt"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    client = bin_dir / "onedrive"
    client.write_text(CLIENT.format(python=sys.executable, events=str(events)))
    client.chmod(0o755)
    environment["PATH"] = f"{bin_dir}{os.pathsep}{environment['PATH']}"

    # The account is written as the application would, in its settings.
    folder = tmp_path / "home" / "OneDrive"
    folder.mkdir()
    account = CloudAccount(
        id=AccountId("probe"),
        display_name="Probe",
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
    )
    config_root = tmp_path / "config" / "cloudsync-gui"
    TomlAccountRepository(config_root / "accounts.toml").save(
        AccountProfile(
            account=account, created_at=datetime.now(UTC), start_automatically=True
        )
    )
    store = OneDriveConfigStore(config_root / "onedrive")
    store.write(account.id, OneDriveConfig.for_account(account))
    directory = store.config_dir(account.id)
    (directory / TOKEN_FILE_NAME).write_text("token")
    create_client_database(directory)
    store.mark_two_way_ready(account.id, folder)
    yield World(environment, events)


def run_until_synchronizing(
    world: World, command: list[str] | None = None, cwd: Path | None = None
) -> subprocess.Popen[str]:
    """Start the application (by default from this project's interpreter)
    and wait until its account synchronizes."""
    application = subprocess.Popen(
        command or [sys.executable, "-c", APPLICATION],
        env=world.environment,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    deadline = time.monotonic() + 30
    while "monitor" not in world.client_events():
        if time.monotonic() > deadline or application.poll() is not None:
            application.kill()
            output, _ = application.communicate()
            pytest.fail(f"The account never started synchronizing:\n{output}")
        time.sleep(0.05)
    return application


def finish(application: subprocess.Popen[str]) -> tuple[int, str]:
    try:
        output, _ = application.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        application.kill()
        output, _ = application.communicate()
        pytest.fail(f"The application did not end:\n{output}")
    return application.returncode, output


@pytest.mark.parametrize(
    "signum",
    [signal.SIGTERM, signal.SIGINT, signal.SIGHUP],
    ids=lambda signum: signum.name,
)
def test_a_termination_signal_stops_the_engines_then_the_application(
    world: World, signum: signal.Signals
) -> None:
    application = run_until_synchronizing(world)

    application.send_signal(signum)
    code, output = finish(application)

    assert code == 0, output
    assert f"{signum.name} received: quitting" in output
    assert "Quitting: stopping 1 synchronization(s)" in output
    # The client was asked to stop and had its time to finish, not killed.
    assert f"signal {signal.SIGTERM}" in world.client_events()
    assert "Traceback" not in output


def test_a_second_signal_does_not_cut_the_engines_short(world: World) -> None:
    application = run_until_synchronizing(world)

    application.send_signal(signal.SIGINT)
    time.sleep(0.3)
    application.send_signal(signal.SIGINT)
    code, output = finish(application)

    assert code == 0, output
    assert "SIGINT received again: already stopping cleanly" in output
    assert output.count("Quitting: stopping") == 1
    assert f"signal {signal.SIGTERM}" in world.client_events()
