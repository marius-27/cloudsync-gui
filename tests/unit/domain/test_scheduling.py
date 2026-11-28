"""When an account synchronizes by itself: intervals, changes and retries."""

from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    DEFAULT_CHANGE_DELAY,
    DEFAULT_RUN_ECHO,
    AccountId,
    CloudAccount,
    ProviderType,
    RetryPolicy,
    SchedulePolicy,
    SyncDirection,
    SyncState,
    SyncStatus,
    SyncTarget,
    has_continuous_mode,
    minimum_sync_interval,
    needs_the_user,
)

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def account(direction: SyncDirection, interval: int = 600) -> CloudAccount:
    return CloudAccount(
        id=AccountId("google-work"),
        display_name="Work",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(
            local_path=Path("/home/u/Drive"),
            remote_path=PurePosixPath("/"),
            direction=direction,
            interval_seconds=interval,
        ),
    )


def failed(**flags: bool) -> SyncStatus:
    starting = SyncStatus(account_id=AccountId("a")).transition_to(SyncState.STARTING)
    return starting.fail("failed", **flags)


class TestContinuousEngines:
    def test_only_onedrive_runs_by_itself(self) -> None:
        assert has_continuous_mode(ProviderType.ONEDRIVE)
        assert not has_continuous_mode(ProviderType.GOOGLE_DRIVE)

    def test_google_drive_minimum_interval_is_five_minutes(self) -> None:
        assert minimum_sync_interval(ProviderType.GOOGLE_DRIVE) == 300  # D17


class TestRetryPolicy:
    def test_doubles_up_to_the_maximum(self) -> None:
        policy = RetryPolicy()
        delays = [policy.delay_after(failures) for failures in range(1, 9)]
        assert delays == [60, 120, 240, 480, 960, 1800, 1800, 1800]

    def test_huge_failure_counts_stay_capped(self) -> None:
        assert RetryPolicy().delay_after(10_000) == 30 * 60

    def test_no_delay_without_failure(self) -> None:
        with pytest.raises(ValueError):
            RetryPolicy().delay_after(0)

    @pytest.mark.parametrize(
        "values",
        [
            {"first_delay": 0},
            {"first_delay": 120, "max_delay": 60},
            {"factor": 0},
            {"factor": True},
            {"first_delay": 1.5},
        ],
    )
    def test_invalid_values_are_refused(self, values: dict[str, object]) -> None:
        with pytest.raises(DomainValidationError):
            RetryPolicy(**values)  # type: ignore[arg-type]


class TestSchedulePolicy:
    def test_follows_the_account(self) -> None:
        policy = SchedulePolicy.for_account(account(SyncDirection.BIDIRECTIONAL, 900))
        assert policy.interval_seconds == 900
        assert policy.watch_local_changes
        assert policy.change_delay_seconds == DEFAULT_CHANGE_DELAY

    @pytest.mark.parametrize(
        ("direction", "watch"),
        [
            (SyncDirection.BIDIRECTIONAL, True),
            (SyncDirection.UPLOAD_ONLY, True),
            (SyncDirection.DOWNLOAD_ONLY, False),
        ],
    )
    def test_local_changes_matter_only_when_uploading(
        self, direction: SyncDirection, watch: bool
    ) -> None:
        assert (
            SchedulePolicy.for_account(account(direction)).watch_local_changes is watch
        )

    def test_never_run_is_due_now(self) -> None:
        policy = SchedulePolicy(interval_seconds=600, watch_local_changes=True)
        assert policy.next_run(now=NOW, last_run_at=None) == NOW

    def test_regular_runs_follow_the_interval(self) -> None:
        policy = SchedulePolicy(interval_seconds=600, watch_local_changes=True)
        last = NOW - timedelta(seconds=100)
        assert policy.next_run(now=NOW, last_run_at=last) == last + timedelta(
            seconds=600
        )

    def test_overdue_runs_are_due_now_not_in_the_past(self) -> None:
        policy = SchedulePolicy(interval_seconds=600, watch_local_changes=True)
        last = NOW - timedelta(hours=5)  # e.g. the laptop was asleep
        assert policy.next_run(now=NOW, last_run_at=last) == NOW

    def test_failures_retry_sooner_with_backoff(self) -> None:
        policy = SchedulePolicy(interval_seconds=3600, watch_local_changes=True)
        retries = [
            policy.next_run(now=NOW, last_run_at=NOW, failures=n) - NOW
            for n in (1, 2, 3)
        ]
        assert retries == [timedelta(seconds=s) for s in (60, 120, 240)]

    def test_a_retry_is_never_later_than_a_regular_run(self) -> None:
        policy = SchedulePolicy(interval_seconds=300, watch_local_changes=True)
        assert policy.next_run(now=NOW, last_run_at=NOW, failures=20) == (
            NOW + timedelta(seconds=300)
        )

    def test_changes_wait_for_a_quiet_moment(self) -> None:
        policy = SchedulePolicy(interval_seconds=600, watch_local_changes=True)
        assert policy.change_run(last_change_at=NOW) == NOW + timedelta(
            seconds=DEFAULT_CHANGE_DELAY
        )

    def test_a_later_change_moves_the_change_run(self) -> None:
        policy = SchedulePolicy(interval_seconds=600, watch_local_changes=True)
        later = NOW + timedelta(seconds=10)
        assert policy.change_run(last_change_at=later) == later + timedelta(
            seconds=DEFAULT_CHANGE_DELAY
        )

    def test_a_change_run_is_never_later_than_the_regular_run(self) -> None:
        policy = SchedulePolicy(interval_seconds=600, watch_local_changes=True)
        regular = NOW + timedelta(seconds=5)
        assert policy.change_run(last_change_at=NOW, regular_run_at=regular) == (
            regular
        )
        far = NOW + timedelta(seconds=500)
        assert policy.change_run(last_change_at=NOW, regular_run_at=far) == (
            NOW + timedelta(seconds=DEFAULT_CHANGE_DELAY)
        )

    def test_changes_right_after_a_run_are_the_engines_echo(self) -> None:
        policy = SchedulePolicy(interval_seconds=600, watch_local_changes=True)
        assert policy.run_echo_seconds == DEFAULT_RUN_ECHO
        assert policy.is_engine_echo(changed_at=NOW, run_ended_at=NOW)
        assert policy.is_engine_echo(
            changed_at=NOW + timedelta(seconds=DEFAULT_RUN_ECHO - 0.1),
            run_ended_at=NOW,
        )
        assert not policy.is_engine_echo(
            changed_at=NOW + timedelta(seconds=DEFAULT_RUN_ECHO), run_ended_at=NOW
        )

    @pytest.mark.parametrize(
        "values",
        [
            {"interval_seconds": 0},
            {"interval_seconds": True},
            {"interval_seconds": 60, "change_delay_seconds": -1},
            {"interval_seconds": 60, "run_echo_seconds": -1},
        ],
    )
    def test_invalid_values_are_refused(self, values: dict[str, object]) -> None:
        arguments: dict[str, object] = {"watch_local_changes": True, **values}
        with pytest.raises(DomainValidationError):
            SchedulePolicy(**arguments)  # type: ignore[arg-type]


class TestNeedsTheUser:
    def test_sign_in_and_reconciliation_wait_for_the_user(self) -> None:
        assert needs_the_user(failed(sign_in_required=True))
        assert needs_the_user(failed(reconciliation_required=True))

    def test_other_failures_are_retried(self) -> None:
        assert not needs_the_user(failed())

    def test_only_errors(self) -> None:
        assert not needs_the_user(SyncStatus(account_id=AccountId("a")))
