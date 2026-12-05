"""Local and cloud space on the dashboard (FR-05, stage 16)."""

import os
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication
from pytestqt.qtbot import QtBot

from cloudsync_gui.application.storage import StorageOverview
from cloudsync_gui.domain.contracts import StorageCallback, StorageReportingProvider
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    AccountStorage,
    CloudAccount,
    LocalUsage,
    ProviderType,
    StorageResult,
    StorageUsage,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.local_usage import measure_local
from cloudsync_gui.infrastructure.processes import ExitStatus, ProcessResult
from cloudsync_gui.infrastructure.providers.onedrive.output import (
    free_space,
    parse_quota,
)
from cloudsync_gui.presentation.labels import (
    cloud_storage_label,
    data_size,
    local_storage_label,
)
from cloudsync_gui.presentation.widgets import AccountCard
from tests.fakes import FakeProvider
from tests.unit.infrastructure.onedrive.test_provider import Harness as OneDrive

QUOTA = """\
Microsoft OneDrive quota information as reported for this Drive ID: 1a2b

Deleted:   0 GB (1048576 bytes)
Remaining: 1022 GB (1097364144128 bytes)
State:     normal
Total:     1024 GB (1099511627776 bytes)
Used:      2 GB (2147483648 bytes)
"""
"""The layout of ``queryOneDriveForQuotaDetails`` in the client v2.5.12."""

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
LOCAL = LocalUsage(used=2048, files=3, free=10**9, total=2 * 10**9)


class TestOneDriveFigures:
    def test_display_quota(self) -> None:
        assert parse_quota(QUOTA) == StorageUsage(
            total=1099511627776, used=2147483648, free=1097364144128, trashed=1048576
        )

    def test_restricted_quota_is_an_error(self) -> None:
        with pytest.raises(ValueError):
            parse_quota(
                "Microsoft OneDrive quota information is being restricted for "
                "this Drive ID: 1a2b"
            )

    def test_free_space_at_the_start_of_a_run(self) -> None:
        line = "Remaining Free Space:  1022 GB (1097364144128 bytes)"
        assert free_space(line) == 1097364144128
        assert free_space("Account Type:          personal") is None


class TestOneDriveProvider:
    def test_asks_the_client_when_stopped(self, tmp_path: Path) -> None:
        onedrive = OneDrive(tmp_path)
        onedrive.sign_in()
        results: list[StorageResult] = []
        onedrive.provider.fetch_storage(onedrive.account, results.append)
        run = onedrive.runner.last
        assert "--display-quota" in run.spec.arguments
        for line in QUOTA.splitlines():
            run.emit(line)
        run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))
        (result,) = results
        assert result.usage is not None and result.usage.total == 1099511627776

    def test_while_running_the_reported_free_space(self, tmp_path: Path) -> None:
        onedrive = OneDrive(tmp_path)
        onedrive.sign_in()
        onedrive.provider.start_sync(onedrive.account)
        results: list[StorageResult] = []
        onedrive.provider.fetch_storage(onedrive.account, results.append)
        assert results[-1].usage is None  # nothing reported yet
        onedrive.runner.last.emit("Remaining Free Space:  1 GB (1073741824 bytes)")
        runs = len(onedrive.runner.runs)
        onedrive.provider.fetch_storage(onedrive.account, results.append)
        assert results[-1] == StorageResult(StorageUsage(free=1073741824))
        assert len(onedrive.runner.runs) == runs  # no second client started

    def test_not_signed_in(self, tmp_path: Path) -> None:
        onedrive = OneDrive(tmp_path)
        results: list[StorageResult] = []
        onedrive.provider.fetch_storage(onedrive.account, results.append)
        assert results[0].sign_in_required
        assert onedrive.runner.runs == []


class TestLocal:
    def test_files_are_added_up_without_following_links(self, tmp_path: Path) -> None:
        (tmp_path / "a.bin").write_bytes(b"x" * 100)
        (tmp_path / "sub").mkdir()
        (tmp_path / "sub" / "b.bin").write_bytes(b"x" * 50)
        (tmp_path / "link").symlink_to("/usr", target_is_directory=True)
        (tmp_path / "file-link").symlink_to(tmp_path / "a.bin")
        usage = measure_local(tmp_path)
        assert (usage.used, usage.files) == (150, 2)
        assert usage.total > 0 and usage.free >= 0

    def test_an_unreadable_folder_is_left_out(self, tmp_path: Path) -> None:
        (tmp_path / "a.bin").write_bytes(b"x" * 10)
        closed = tmp_path / "closed"
        closed.mkdir()
        (closed / "b.bin").write_bytes(b"x" * 99)
        closed.chmod(0)
        try:
            if os.access(closed, os.R_OK):
                pytest.skip("running with permissions that read anything")
            assert measure_local(tmp_path).used == 10
        finally:
            closed.chmod(0o700)

    def test_a_missing_folder_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(OSError):
            measure_local(tmp_path / "gone")

    @pytest.mark.parametrize("bad", [-1, True, 1.5])
    def test_figures_are_validated(self, bad: object) -> None:
        with pytest.raises(DomainValidationError):
            LocalUsage(used=bad, files=0, free=0, total=0)  # type: ignore[arg-type]


class CloudProvider(FakeProvider, StorageReportingProvider):
    def __init__(self) -> None:
        super().__init__(ProviderType.GOOGLE_DRIVE)
        self.asked = 0

    def fetch_storage(self, account: CloudAccount, on_result: StorageCallback) -> None:
        self.asked += 1
        on_result(StorageResult(StorageUsage(total=100, used=40, free=60)))


class Overview:
    def __init__(self, account: CloudAccount, provider: object) -> None:
        self.now = NOW
        self.reports: list[tuple[AccountId, AccountStorage]] = []
        self.measured = 0

        def measure(folder: Path) -> LocalUsage:
            assert folder == account.sync_target.local_path
            self.measured += 1
            return LOCAL

        self.overview = StorageOverview(
            lambda _: provider,  # type: ignore[arg-type, return-value]
            measure_local=measure,
            background=lambda work, done: done(work()),
            clock=lambda: self.now,
            account_of=lambda _: account,
            on_changed=lambda account_id, s: self.reports.append((account_id, s)),
        )


def test_local_and_cloud_figures(google_account: CloudAccount) -> None:
    provider = CloudProvider()
    setup = Overview(google_account, provider)
    setup.overview.refresh(google_account)
    expected = AccountStorage(
        local=LOCAL, cloud=StorageResult(StorageUsage(total=100, used=40, free=60))
    )
    assert setup.reports[-1] == (google_account.id, expected)
    assert setup.overview.known(google_account.id) == expected


def test_the_cloud_is_asked_at_most_every_ten_minutes(
    google_account: CloudAccount,
) -> None:
    provider = CloudProvider()
    setup = Overview(google_account, provider)
    setup.overview.refresh(google_account)
    setup.now += timedelta(minutes=5)
    setup.overview.refresh(google_account)
    assert (provider.asked, setup.measured) == (1, 2)
    setup.overview.refresh(google_account, force_cloud=True)
    setup.now += timedelta(minutes=11)
    setup.overview.refresh(google_account)
    assert provider.asked == 3


def test_engines_that_cannot_say_are_not_asked(google_account: CloudAccount) -> None:
    setup = Overview(google_account, FakeProvider(ProviderType.GOOGLE_DRIVE))
    setup.overview.refresh(google_account)
    assert setup.reports[-1][1] == AccountStorage(local=LOCAL)


def test_a_folder_that_cannot_be_measured(google_account: CloudAccount) -> None:
    provider = FakeProvider(ProviderType.GOOGLE_DRIVE)
    reports: list[AccountStorage] = []

    def fail(_: Path) -> LocalUsage:
        raise FileNotFoundError("No such folder")

    overview = StorageOverview(
        lambda _: provider,
        measure_local=fail,
        background=lambda work, done: done(work()),
        clock=lambda: NOW,
        account_of=lambda _: google_account,
        on_changed=lambda _id, s: reports.append(s),
    )
    overview.refresh(google_account)
    assert reports[-1].local is None
    assert reports[-1].local_error == "No such folder"


def test_measured_again_after_each_run(google_account: CloudAccount) -> None:
    setup = Overview(google_account, CloudProvider())
    on_status = setup.overview.on_status
    done = SyncStatus(account_id=google_account.id, last_sync_at=NOW)
    on_status(replace(done, state=SyncState.SYNCING))
    assert setup.measured == 0
    on_status(done)
    on_status(done)  # the same run reported twice
    assert setup.measured == 1
    on_status(SyncStatus(account_id=google_account.id, last_sync_at=NOW + timedelta(1)))
    assert setup.measured == 2


class SigningIn(StorageReportingProvider, FakeProvider):
    """Refuses until signed in; answers when the test says so."""

    def __init__(self) -> None:
        super().__init__(ProviderType.GOOGLE_DRIVE)
        self.signed_in = False
        self.waiting: list[StorageCallback] = []

    def fetch_storage(self, account: CloudAccount, on_result: StorageCallback) -> None:
        if not self.signed_in:
            on_result(
                StorageResult(
                    None, "This account is not signed in yet.", sign_in_required=True
                )
            )
        else:
            self.waiting.append(on_result)


def test_asked_again_after_signing_in(google_account: CloudAccount) -> None:
    provider = SigningIn()
    setup = Overview(google_account, provider)
    setup.overview.refresh(google_account, force_cloud=True)  # just added
    cloud = setup.overview.known(google_account.id).cloud
    assert cloud is not None and cloud.sign_in_required

    provider.signed_in = True
    setup.overview.signed_in(google_account)
    # The refusal goes at once, not when the service has answered.
    assert setup.reports[-1][1] == AccountStorage(local=LOCAL)
    assert len(provider.waiting) == 1

    usage = StorageResult(StorageUsage(total=100, used=40, free=60))
    provider.waiting[0](usage)
    assert setup.overview.known(google_account.id).cloud == usage


def test_signing_in_again_keeps_the_figures_until_the_answer(
    google_account: CloudAccount,
) -> None:
    provider = SigningIn()
    provider.signed_in = True
    setup = Overview(google_account, provider)
    setup.overview.refresh(google_account)
    usage = StorageResult(StorageUsage(total=100, used=40, free=60))
    provider.waiting.pop()(usage)

    setup.overview.signed_in(google_account)  # renewed within ten minutes
    assert setup.overview.known(google_account.id).cloud == usage
    assert len(provider.waiting) == 1


def test_labels(qapp: QCoreApplication) -> None:
    assert local_storage_label(AccountStorage()) is None
    assert local_storage_label(AccountStorage(local=LOCAL)) == (
        f"On this computer: {data_size(2048)} in 3 file(s) · "
        f"{data_size(10**9)} free on disk"
    )
    full = AccountStorage(
        cloud=StorageResult(StorageUsage(total=100, used=40, free=60))
    )
    assert cloud_storage_label(full) == (
        f"Online: {data_size(40)} of {data_size(100)} used · {data_size(60)} free"
    )
    free_only = AccountStorage(cloud=StorageResult(StorageUsage(free=60)))
    assert cloud_storage_label(free_only) == f"Online: {data_size(60)} free"
    failed = AccountStorage(cloud=StorageResult(None, "Signed out"))
    assert cloud_storage_label(failed) == "Online: Signed out"
    assert cloud_storage_label(AccountStorage()) is None


def test_the_card(qtbot: QtBot, google_account: CloudAccount) -> None:
    card = AccountCard(google_account, SyncStatus(account_id=google_account.id))
    qtbot.addWidget(card)
    assert card.local_storage_label.isHidden() and card.cloud_storage_label.isHidden()
    card.set_storage(AccountStorage(local=LOCAL))
    assert not card.local_storage_label.isHidden()
    assert card.cloud_storage_label.isHidden()
