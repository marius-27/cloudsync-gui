"""What every CloudProvider must do, whatever engine it drives.

Subclass :class:`CloudProviderContract` with a ``world`` fixture to run
these tests against a provider. The world gives the provider real processes
(QtProcessRunner) and a simulated engine: a script, written by
:func:`simulated_engine`, that prints what the real engine prints in each
situation and notes what it was asked to do. No account and no network are
needed, so the same guarantees are checked for every service, on any
computer.
"""

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import (
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncState,
    SyncStatus,
)
from tests.integration.test_qt_process_runner import wait_until

MODES = ("ok", "slow", "fail", "auth", "offline")
"""What the simulated engine does in its next runs:

- ok: synchronizes and ends with 0 (a continuous engine keeps running);
- slow: keeps working until it is asked to stop (SIGTERM);
- fail: an error that is none of the ones below, exit code 1;
- auth: the sign-in has expired or was revoked, exit code 1;
- offline: the service cannot be reached, exit code 1.
"""

FAILURES = ("fail", "auth", "offline")

ENGINE = """#!{python}
import json, os, signal, sys, time
arguments = sys.argv[1:]
state = {state!r}
if not any(marker in arguments for marker in {runs!r}):
    sys.exit(0)  # a helper command (listing, checks): nothing to simulate
for account in {accounts!r}:
    # Each account's own notes, found by its directory in the arguments.
    if any(account in arg.split(os.sep) for arg in arguments):
        state = os.path.join(state, account)
        os.makedirs(state, exist_ok=True)
        break
mode_file = os.path.join(state, "mode")
mode = open(mode_file).read().strip() if os.path.exists(mode_file) else "ok"
continuous = any(marker in arguments for marker in {continuous!r})
def note(text):
    with open(os.path.join(state, "events"), "a") as events:
        events.write(text + "\\n")
def stop(signum, frame):
    note("stopped")
    sys.exit(0)
signal.signal(signal.SIGTERM, stop)
with open(os.path.join(state, "arguments"), "a") as log:
    log.write(json.dumps(arguments) + "\\n")
note(("continuous " if continuous else "once ") + mode)
for line in {lines!r}.get(mode, []):
    print(line, file=getattr(sys, {stream!r}), flush=True)
if mode in {failures!r}:
    sys.exit(1)
if mode == "slow" or continuous:
    while True:
        time.sleep(0.05)
"""


def simulated_engine(
    path: Path,
    state: Path,
    *,
    runs: Sequence[str],
    continuous: Sequence[str],
    lines: Mapping[str, Sequence[str]],
    stream: str = "stdout",
    accounts: Sequence[str] = (),
) -> Path:
    """Write the simulated engine at ``path``, noting into ``state``.

    ``runs`` are arguments that mark a synchronization run (other commands
    end at once, successfully); ``continuous`` those of a run that keeps
    watching for changes; ``lines`` what the engine prints in each mode,
    on ``stream`` (rclone logs to stderr, the OneDrive client to stdout).
    A run given a path with one of ``accounts`` as a directory name notes
    into ``state/<account>`` instead, so accounts can be told apart.
    """
    state.mkdir(parents=True, exist_ok=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        ENGINE.format(
            python=sys.executable,
            state=str(state),
            runs=tuple(runs),
            continuous=tuple(continuous),
            lines={mode: list(text) for mode, text in lines.items()},
            failures=FAILURES,
            stream=stream,
            accounts=tuple(accounts),
        )
    )
    path.chmod(0o755)
    return path


@dataclass
class World:
    """A provider wired to a simulated engine, and one account ready to run."""

    provider: CloudProvider
    provider_type: ProviderType
    engine_name: str
    account: CloudAccount
    state: Path
    """Where the simulated engine notes what it does."""
    found: Callable[[EngineInfo], CloudProvider]
    """The same provider on a computer where looking for the engine found
    ``info`` (the program is there only if it is installed)."""

    def behave(self, mode: str) -> None:
        assert mode in MODES
        (self.state / "mode").write_text(mode)

    def events(self) -> list[str]:
        events = self.state / "events"
        return events.read_text().splitlines() if events.exists() else []

    def runs(self) -> list[list[str]]:
        log = self.state / "arguments"
        if not log.exists():
            return []
        return [json.loads(line) for line in log.read_text().splitlines()]

    def status(self) -> SyncStatus:
        return self.provider.get_status(self.account)

    def wait_until_ended(self) -> SyncStatus:
        wait_until(lambda: not self.status().is_active, timeout_ms=10_000)
        return self.status()

    def wait_until_engine_runs(self) -> None:
        wait_until(lambda: bool(self.events()), timeout_ms=10_000)


class CloudProviderContract:
    """Not collected by itself (no ``Test`` prefix); subclass it."""

    @pytest.fixture
    def world(self) -> World:
        raise NotImplementedError

    def test_it_says_which_service_it_handles(self, world: World) -> None:
        assert world.provider.provider_type is world.provider_type

    def test_it_reports_the_installed_engine(self, world: World) -> None:
        engine = world.provider.check_engine()
        assert engine.name == world.engine_name
        assert engine.installed and engine.usable
        assert engine.version

    @pytest.mark.parametrize("engine", ["missing", "too old"])
    def test_without_a_usable_engine_nothing_runs_and_the_user_is_told(
        self, world: World, engine: str
    ) -> None:
        name = world.engine_name
        provider = world.found(
            EngineInfo(name=name, installed=False)
            if engine == "missing"
            else EngineInfo(name=name, installed=True, version="v0.1", supported=False)
        )
        assert not provider.check_engine().usable
        provider.sync_now(world.account)
        status = provider.get_status(world.account)
        assert status.state is SyncState.ERROR
        assert world.engine_name.lower() in (status.error_message or "").lower()
        assert world.runs() == []

    def test_an_account_that_never_ran_is_stopped(self, world: World) -> None:
        status = world.status()
        assert status.account_id == world.account.id
        assert status.state is SyncState.STOPPED
        assert not status.is_active
        assert status.last_sync_at is None
        assert status.error_message is None

    def test_a_run_ends_by_itself_and_is_remembered(self, world: World) -> None:
        world.provider.sync_now(world.account)
        status = world.wait_until_ended()
        assert status.state is SyncState.STOPPED, status.error_message
        assert status.last_sync_at is not None
        assert world.events() == ["once ok"]

    def test_a_run_does_not_wait_for_the_engine(self, world: World) -> None:
        """The GUI stays responsive: the call returns while the engine works."""
        world.behave("slow")
        world.provider.sync_now(world.account)
        assert world.status().is_active  # at once, before the engine ends
        world.wait_until_engine_runs()
        assert world.status().is_active
        world.provider.stop_sync(world.account)
        world.wait_until_ended()

    def test_stopping_asks_the_engine_to_end_cleanly(self, world: World) -> None:
        world.behave("slow")
        world.provider.sync_now(world.account)
        world.wait_until_engine_runs()

        world.provider.stop_sync(world.account)

        status = world.wait_until_ended()
        assert status.state is SyncState.STOPPED
        assert status.error_message is None  # stopping is not a failure
        assert world.events() == ["once slow", "stopped"]  # SIGTERM, not killed

    def test_stopping_what_does_not_run_changes_nothing(self, world: World) -> None:
        world.provider.stop_sync(world.account)
        assert world.status().state is SyncState.STOPPED
        assert world.runs() == []

    def test_continuous_synchronization_runs_until_stopped(self, world: World) -> None:
        world.behave("slow")
        world.provider.start_sync(world.account)
        world.wait_until_engine_runs()
        assert world.status().is_active

        world.provider.stop_sync(world.account)

        assert world.wait_until_ended().state is SyncState.STOPPED
        assert world.events()[-1] == "stopped"

    def test_a_failed_run_is_an_error_until_one_succeeds(self, world: World) -> None:
        world.behave("fail")
        world.provider.sync_now(world.account)
        status = world.wait_until_ended()
        assert status.state is SyncState.ERROR
        assert status.error_message
        assert not status.sign_in_required
        assert not status.offline

        world.behave("ok")
        world.provider.sync_now(world.account)
        status = world.wait_until_ended()
        assert status.state is SyncState.STOPPED, status.error_message
        assert status.error_message is None

    def test_an_expired_sign_in_asks_the_user_to_sign_in(self, world: World) -> None:
        world.behave("auth")
        world.provider.sync_now(world.account)
        status = world.wait_until_ended()
        assert status.state is SyncState.ERROR
        assert status.sign_in_required
        assert not status.offline

    def test_an_unreachable_service_is_reported_as_offline(self, world: World) -> None:
        world.behave("offline")
        world.provider.sync_now(world.account)
        status = world.wait_until_ended()
        assert status.state is SyncState.ERROR
        assert status.offline
        assert not status.sign_in_required

    @pytest.mark.parametrize("mode", FAILURES)
    def test_every_run_works_on_this_accounts_files_only(
        self, world: World, mode: str
    ) -> None:
        """Whatever happens, the engine was given this account's settings."""
        world.behave(mode)
        world.provider.sync_now(world.account)
        world.wait_until_ended()
        (arguments,) = world.runs()
        assert any(str(world.account.id) in argument for argument in arguments)
