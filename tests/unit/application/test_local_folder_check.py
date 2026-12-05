"""No run, of any kind, starts while the local folder cannot be used."""

import pytest

from cloudsync_gui.application.errors import (
    LocalFolderError,
    PreviewNotSupportedError,
)
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import CloudAccount, ProviderType
from tests.fakes import FakeReconcilingProvider


@pytest.fixture
def provider() -> FakeReconcilingProvider:
    return FakeReconcilingProvider(ProviderType.GOOGLE_DRIVE)


def test_every_kind_of_run_is_refused(
    provider: FakeReconcilingProvider, google_account: CloudAccount
) -> None:
    checked: list[CloudAccount] = []

    def missing(account: CloudAccount) -> str:
        checked.append(account)
        return "The folder does not exist."

    sync = SyncService(lambda _: provider, folder_problem=missing)
    for run in (
        sync.start,
        sync.sync_now,
        lambda account: sync.reconcile(account, confirmed=True),
    ):
        with pytest.raises(LocalFolderError, match="does not exist"):
            run(google_account)
    assert provider.calls == []
    assert checked == [google_account] * 3


def test_a_usable_folder_lets_the_run_start(
    provider: FakeReconcilingProvider, google_account: CloudAccount
) -> None:
    SyncService(lambda _: provider, folder_problem=lambda _: None).sync_now(
        google_account
    )
    assert provider.calls == [("sync_now", google_account.id)]


def test_a_running_account_is_reported_as_running_first(
    provider: FakeReconcilingProvider, google_account: CloudAccount
) -> None:
    """The folder may vanish during a run; "already running" is the news."""
    problems: list[str | None] = [None]
    sync = SyncService(lambda _: provider, folder_problem=lambda _: problems[-1])
    sync.sync_now(google_account)
    problems.append("gone")
    with pytest.raises(Exception, match="already synchronizing"):
        sync.sync_now(google_account)


def test_a_preview_gets_the_same_checks_as_a_run(
    provider: FakeReconcilingProvider, google_account: CloudAccount
) -> None:
    sync = SyncService(lambda _: provider, folder_problem=lambda _: "gone")
    with pytest.raises(LocalFolderError):
        sync.preview(google_account, lambda _: None)


def test_engines_without_a_dry_run_say_so(
    provider: FakeReconcilingProvider, google_account: CloudAccount
) -> None:
    with pytest.raises(PreviewNotSupportedError):
        SyncService(lambda _: provider).preview(google_account, lambda _: None)
