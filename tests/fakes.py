"""Test doubles that stand in for real sync engines and processes."""

from collections.abc import Callable
from dataclasses import dataclass, field

from cloudsync_gui.domain.contracts import (
    CloudProvider,
    CredentialStore,
    ForcingProvider,
    ReconcilingProvider,
)
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    CredentialKey,
    EngineInfo,
    ProviderType,
    Secret,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    FinishedCallback,
    OutputCallback,
    OutputLine,
    OutputStream,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)
from cloudsync_gui.infrastructure.processes.contract import DEFAULT_GRACE_PERIOD


class FakeProvider(CloudProvider):
    """An in-memory provider that records calls instead of running processes."""

    def __init__(
        self,
        provider_type: ProviderType = ProviderType.ONEDRIVE,
        *,
        engine_installed: bool = True,
    ) -> None:
        self._provider_type = provider_type
        self.engine_installed = engine_installed
        self.calls: list[tuple[str, AccountId]] = []
        self._statuses: dict[AccountId, SyncStatus] = {}

    @property
    def provider_type(self) -> ProviderType:
        return self._provider_type

    def check_engine(self) -> EngineInfo:
        return EngineInfo(
            name=f"fake-{self._provider_type}",
            installed=self.engine_installed,
            version="1.0" if self.engine_installed else None,
        )

    def start_sync(self, account: CloudAccount) -> None:
        self.calls.append(("start", account.id))
        self._statuses[account.id] = self.get_status(account).transition_to(
            SyncState.STARTING
        )

    def sync_now(self, account: CloudAccount) -> None:
        self.calls.append(("sync_now", account.id))
        self._statuses[account.id] = self.get_status(account).transition_to(
            SyncState.STARTING
        )

    def stop_sync(self, account: CloudAccount) -> None:
        self.calls.append(("stop", account.id))
        self._statuses[account.id] = SyncStatus(account_id=account.id)

    def get_status(self, account: CloudAccount) -> SyncStatus:
        return self._statuses.get(account.id, SyncStatus(account_id=account.id))

    def set_status(self, status: SyncStatus) -> None:
        """As if the engine had reported ``status``."""
        self._statuses[status.account_id] = status


class FakeReconcilingProvider(FakeProvider, ReconcilingProvider):
    """A fake provider whose two-way runs start with a reconciliation."""

    def reconcile(self, account: CloudAccount) -> None:
        self.calls.append(("reconcile", account.id))
        self._statuses[account.id] = self.get_status(account).transition_to(
            SyncState.STARTING
        )


class FakeForcingProvider(FakeProvider, ForcingProvider):
    """A fake provider whose runs can go past the deletion limit once."""

    def sync_past_deletion_limit(self, account: CloudAccount) -> None:
        self.calls.append(("sync_past_deletion_limit", account.id))
        self._statuses[account.id] = self.get_status(account).transition_to(
            SyncState.STARTING
        )


class FakeProcessHandle(ProcessHandle):
    """A process that only exists in memory."""

    def __init__(self, spec: ProcessSpec) -> None:
        self._spec = spec
        self.running = True
        self.stop_requests: list[float] = []

    @property
    def spec(self) -> ProcessSpec:
        return self._spec

    @property
    def is_running(self) -> bool:
        return self.running

    def stop(self, *, grace_period: float = DEFAULT_GRACE_PERIOD) -> None:
        self.stop_requests.append(grace_period)


@dataclass
class FakeRun:
    """One started fake process; the test decides what it prints and when it ends."""

    spec: ProcessSpec
    handle: FakeProcessHandle
    on_finished: FinishedCallback
    on_output: OutputCallback | None
    results: list[ProcessResult] = field(default_factory=list)

    def emit(self, text: str, stream: OutputStream = OutputStream.STDOUT) -> None:
        if self.on_output is not None:
            self.on_output(OutputLine(stream, text))

    def finish(self, result: ProcessResult) -> None:
        self.handle.running = False
        self.results.append(result)
        self.on_finished(result)


class FakeProcessRunner(ProcessRunner):
    """Records what would have been started, without starting anything."""

    def __init__(self) -> None:
        self.runs: list[FakeRun] = []

    @property
    def last(self) -> FakeRun:
        return self.runs[-1]

    def start(
        self,
        spec: ProcessSpec,
        *,
        on_finished: FinishedCallback,
        on_output: OutputCallback | None = None,
    ) -> ProcessHandle:
        run = FakeRun(spec, FakeProcessHandle(spec), on_finished, on_output)
        self.runs.append(run)
        return run.handle

    def shutdown(self, *, grace_period: float = DEFAULT_GRACE_PERIOD) -> None:
        for run in self.runs:
            if run.handle.running:
                run.finish(ProcessResult(exit_status=ExitStatus.STOPPED))


class InMemoryCredentialStore(CredentialStore):
    """Keeps secrets in a dict: nothing is written anywhere."""

    def __init__(self) -> None:
        self.secrets: dict[CredentialKey, Secret] = {}

    @property
    def description(self) -> str:
        return "memory (tests only)"

    def get(self, key: CredentialKey) -> Secret | None:
        return self.secrets.get(key)

    def set(self, key: CredentialKey, secret: Secret) -> None:
        self.secrets[key] = secret

    def delete(self, key: CredentialKey) -> None:
        self.secrets.pop(key, None)


class FakeScheduler:
    """Collects scheduled callbacks; the test decides when time has passed."""

    def __init__(self) -> None:
        self.pending: list[tuple[float, Callable[[], None]]] = []
        self.cancelled = 0

    def __call__(
        self, seconds: float, callback: Callable[[], None]
    ) -> Callable[[], None]:
        entry = (seconds, callback)
        self.pending.append(entry)

        def cancel() -> None:
            if entry in self.pending:
                self.pending.remove(entry)
                self.cancelled += 1

        return cancel

    def run_all(self) -> None:
        """As if every delay had passed."""
        due, self.pending = self.pending, []
        for _, callback in due:
            callback()
