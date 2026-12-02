"""GoogleDriveProvider driven by a fake process runner."""

import json
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    EngineInfo,
    ProviderType,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.processes.inspection import RunningProcess
from cloudsync_gui.infrastructure.providers.google_drive import (
    RECONCILIATION_REQUIRED,
    DriveScope,
    DriveSettings,
    GoogleDriveProvider,
    RcloneConfigStore,
    RcloneDetection,
    StorageResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.provider import (
    SIGN_IN_EXPIRED,
)
from tests.fakes import FakeProcessRunner

RCLONE = Path("/usr/bin/rclone")
USABLE = RcloneDetection(
    info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
    executable=RCLONE,
)


NOW = datetime(2026, 11, 27, 9, 30, tzinfo=UTC)
REFRESH_TOKEN = "1//first-sign-in"


class Harness:
    def __init__(self, root: Path, detection: RcloneDetection = USABLE) -> None:
        self.runner = FakeProcessRunner()
        self.store = RcloneConfigStore(root / "config", root / "state", root / "cache")
        self.changes: list[SyncStatus] = []
        self.processes: list[RunningProcess] = []
        self.stopped: list[int] = []
        """Processes the provider asked to stop (never real ones)."""
        self.backup_root = root / "data" / "backups"
        self.protected = root / "protected"
        self.provider = GoogleDriveProvider(
            self.runner,
            self.store,
            detect=lambda: detection,
            on_status_changed=self.changes.append,
            clock=lambda: NOW,
            backup_root=self.backup_root,
            protected_folders=[self.protected],
            find_processes=lambda: self.processes,
            terminate=self.stopped.append,
        )
        self.root = root

    def account(
        self, direction: SyncDirection = SyncDirection.BIDIRECTIONAL
    ) -> CloudAccount:
        return CloudAccount(
            id=AccountId("work"),
            display_name="Work",
            provider=ProviderType.GOOGLE_DRIVE,
            sync_target=SyncTarget(
                local_path=self.root / "GoogleDrive",
                remote_path=PurePosixPath("/"),
                direction=direction,
            ),
        )

    def sign_in(
        self,
        account: CloudAccount,
        scope: DriveScope = DriveScope.FULL,
        refresh_token: str = REFRESH_TOKEN,
    ) -> None:
        path = self.store.write(account.id, DriveSettings(scope=scope))
        token = json.dumps({"access_token": "x", "refresh_token": refresh_token})
        path.write_text(path.read_text().rstrip() + f"\ntoken = {token}\n")

    def storage(self, account: CloudAccount) -> list[StorageResult]:
        results: list[StorageResult] = []
        self.provider.fetch_storage(account, results.append)
        return results


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


class TestStartSync:
    def test_not_signed_in(self, harness: Harness) -> None:
        account = harness.account()
        harness.provider.start_sync(account)

        status = harness.provider.get_status(account)
        assert status.state is SyncState.ERROR
        assert status.error_message == "This account is not signed in yet."
        assert harness.runner.runs == []

    def test_two_way_asks_for_the_initial_reconciliation(
        self, harness: Harness
    ) -> None:
        account = harness.account()
        harness.sign_in(account)
        (harness.root / "GoogleDrive").mkdir()
        harness.provider.start_sync(account)

        status = harness.provider.get_status(account)
        assert status.error_message == RECONCILIATION_REQUIRED
        assert status.reconciliation_required
        assert not status.sign_in_required
        assert harness.runner.runs == []  # never started without consent
        assert [change.state for change in harness.changes] == [
            SyncState.STARTING,
            SyncState.ERROR,
        ]

    def test_unsupported_rclone_gives_the_exact_reason(self, tmp_path: Path) -> None:
        harness = Harness(
            tmp_path,
            RcloneDetection(
                info=EngineInfo(
                    name="rclone",
                    installed=True,
                    version="v1.76.0",
                    supported=False,
                    unsupported_reason="This rclone build has no Google Drive backend.",
                ),
                executable=RCLONE,
            ),
        )
        account = harness.account()
        harness.provider.start_sync(account)
        assert harness.provider.get_status(account).error_message == (
            "This rclone build has no Google Drive backend."
        )

    @pytest.mark.parametrize(
        ("direction", "scope"),
        [
            (SyncDirection.DOWNLOAD_ONLY, "drive.readonly"),
            (SyncDirection.BIDIRECTIONAL, "drive"),
            (SyncDirection.UPLOAD_ONLY, "drive"),
        ],
    )
    def test_scope_follows_direction(
        self, harness: Harness, direction: SyncDirection, scope: str
    ) -> None:
        account = harness.account(direction)
        harness.provider.start_sync(account)
        text = harness.store.config_file(account.id).read_text()
        assert f"scope = {scope}\n" in text

    def test_can_retry_after_error(self, harness: Harness) -> None:
        account = harness.account()
        harness.provider.start_sync(account)
        harness.sign_in(account)
        (harness.root / "GoogleDrive").mkdir()
        harness.provider.start_sync(account)
        assert harness.provider.get_status(account).reconciliation_required

    def test_engine_detection_is_cached_until_refreshed(self, tmp_path: Path) -> None:
        calls: list[int] = []

        def detect() -> RcloneDetection:
            calls.append(1)
            return USABLE

        provider = GoogleDriveProvider(
            FakeProcessRunner(),
            RcloneConfigStore(tmp_path, tmp_path, tmp_path),
            detect=detect,
        )
        provider.check_engine()
        provider.check_engine()
        provider.refresh_engine()
        assert len(calls) == 2


class TestFetchStorage:
    def test_reports_usage(self, harness: Harness) -> None:
        account = harness.account()
        harness.sign_in(account)
        results = harness.storage(account)

        run = harness.runner.last
        assert list(run.spec.arguments[-3:]) == ["about", "gdrive:", "--json"]
        assert run.spec.arguments[1] == str(harness.store.config_file(account.id))
        assert results == []  # nothing until the process ends

        run.emit('{"total": 100,')
        run.emit('"used": 40}')
        run.emit("NOTICE: a log line", OutputStream.STDERR)
        run.finish(ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0))

        assert len(results) == 1
        usage = results[0].usage
        assert usage is not None
        assert usage.used_fraction == 0.4

    def test_rclone_failure_is_explained(self, harness: Harness) -> None:
        account = harness.account()
        harness.sign_in(account)
        results = harness.storage(account)
        harness.runner.last.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL,
                exit_code=1,
                error_output=("CRITICAL: Failed to create file system: no route",),
            )
        )
        assert results == [
            StorageResult(
                None,
                "Could not read the storage usage. "
                "CRITICAL: Failed to create file system: no route",
            )
        ]

    @pytest.mark.parametrize(
        "line",
        [
            "CRITICAL: couldn't fetch token: invalid_grant",
            'oauth2: "invalid_grant" "Token has been expired or revoked."',
            "failed to get token - please run: rclone config reconnect gdrive: - x",
        ],
    )
    def test_expired_sign_in_is_recognised(self, harness: Harness, line: str) -> None:
        account = harness.account()
        harness.sign_in(account)
        results = harness.storage(account)
        harness.runner.last.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL, exit_code=1, error_output=(line, "x")
            )
        )
        assert results == [StorageResult(None, SIGN_IN_EXPIRED, sign_in_required=True)]

    def test_unreadable_output_is_an_error(self, harness: Harness) -> None:
        account = harness.account()
        harness.sign_in(account)
        results = harness.storage(account)
        harness.runner.last.emit("not json")
        harness.runner.last.finish(
            ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)
        )
        assert results[0].usage is None
        assert "JSON" in (results[0].error or "")

    def test_not_signed_in_runs_nothing(self, harness: Harness) -> None:
        results = harness.storage(harness.account())
        assert results == [
            StorageResult(
                None, "This account is not signed in yet.", sign_in_required=True
            )
        ]
        assert harness.runner.runs == []


def test_sync_now_asks_for_the_initial_reconciliation_too(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    account = harness.account()
    harness.sign_in(account)
    (harness.root / "GoogleDrive").mkdir()
    harness.provider.sync_now(account)
    status = harness.provider.get_status(account)
    assert status.state is SyncState.ERROR
    assert status.reconciliation_required
    assert harness.runner.runs == []
