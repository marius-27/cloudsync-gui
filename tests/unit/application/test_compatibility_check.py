"""The "check compatibility" use case (D31)."""

from pathlib import PurePosixPath

import pytest

from cloudsync_gui.application.errors import CompatibilityCheckNotSupportedError
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.contracts import (
    CancelCheck,
    CompatibilityCallback,
    CompatibilityCheckingProvider,
)
from cloudsync_gui.domain.models import (
    CloudAccount,
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
    ProviderType,
)
from tests.fakes import FakeProvider

REPORT = CompatibilityReport(
    (
        CompatibilityIssue(
            CompatibilityProblem.UNEXPORTABLE_DOCUMENT, PurePosixPath("Form"), "form"
        ),
    ),
    3,
)


class FakeCheckingProvider(FakeProvider, CompatibilityCheckingProvider):
    def __init__(self) -> None:
        super().__init__(ProviderType.GOOGLE_DRIVE, engine_installed=False)
        self.cancelled = 0

    def check_compatibility(
        self, account: CloudAccount, on_done: CompatibilityCallback
    ) -> CancelCheck:
        on_done(REPORT)

        def cancel() -> None:
            self.cancelled += 1

        return cancel


def test_checks_through_the_accounts_provider(google_account: CloudAccount) -> None:
    provider = FakeCheckingProvider()
    results: list[object] = []
    cancel = SyncService(lambda _: provider).check_compatibility(
        google_account, results.append
    )
    assert results == [REPORT]
    cancel()
    assert provider.cancelled == 1
    # Read-only: none of a run's checks (here, the missing engine) apply.
    assert provider.calls == []


def test_engines_without_a_check_are_refused(google_account: CloudAccount) -> None:
    service = SyncService(lambda _: FakeProvider(ProviderType.GOOGLE_DRIVE))
    with pytest.raises(CompatibilityCheckNotSupportedError):
        service.check_compatibility(google_account, lambda _: None)
