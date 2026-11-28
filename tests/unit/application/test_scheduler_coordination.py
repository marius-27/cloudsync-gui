"""Several accounts: a limited number of runs at once, overlaps in turn."""

import pytest

from cloudsync_gui.application.scheduling import PeriodicScheduler
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import AccountId, CloudAccount
from tests.fakes import FakeScheduler
from tests.unit.application.test_overlapping_runs import in_folder
from tests.unit.application.test_periodic_scheduler import (
    NOW,
    ScriptedProvider,
    make_account,
)


class Accounts:
    """Accounts on separate folders (a, b, c, d) and one inside a's (a_team)."""

    def __init__(self, max_parallel: int | None = 2) -> None:
        self.provider = ScriptedProvider()
        self.timers = FakeScheduler()
        base = make_account()
        self.by_name = {
            name: in_folder(base, f"/home/u/{folder}", name)
            for name, folder in [
                ("a", "A"),
                ("b", "B"),
                ("c", "C"),
                ("d", "D"),
                ("a_team", "A/Team"),
            ]
        }
        saved = {account.id: account for account in self.by_name.values()}
        self.sync = SyncService(
            lambda _: self.provider, accounts=lambda: list(saved.values())
        )
        self.scheduler = PeriodicScheduler(
            self.sync,
            saved.get,
            schedule=self.timers,
            clock=lambda: NOW,
            max_parallel=max_parallel,
        )
        self.provider.listener.append(self.scheduler)

    def __getitem__(self, name: str) -> CloudAccount:
        return self.by_name[name]

    def running(self) -> list[str]:
        return [
            name
            for name, account in self.by_name.items()
            if self.provider.get_status(account).is_active
        ]

    def give_turns(self) -> None:
        """Run what is due now (turns), not the timers of later runs."""
        due = [entry for entry in self.timers.pending if entry[0] == 0]
        for entry in due:
            self.timers.pending.remove(entry)
            entry[1]()

    def delays(self) -> list[float]:
        return sorted(seconds for seconds, _ in self.timers.pending)


@pytest.fixture
def accounts() -> Accounts:
    return Accounts()


def started_with_the_application(accounts: Accounts, *names: str) -> None:
    for name in names:
        accounts.scheduler.enable(accounts[name], wait_turn=True)
    accounts.give_turns()


def test_accounts_started_with_the_application_take_turns(
    accounts: Accounts,
) -> None:
    started_with_the_application(accounts, "a", "b", "c", "d")
    assert accounts.running() == ["a", "b"]
    assert accounts.scheduler.is_waiting_turn(AccountId("c"))

    accounts.provider.finish(accounts["a"])
    accounts.give_turns()
    assert accounts.running() == ["b", "c"]  # in the order they became due

    accounts.provider.finish(accounts["b"])
    accounts.give_turns()
    assert accounts.running() == ["c", "d"]
    assert not accounts.scheduler.is_waiting_turn(AccountId("d"))


def test_a_scheduled_run_due_while_slots_are_taken_waits(
    accounts: Accounts,
) -> None:
    started_with_the_application(accounts, "a")
    accounts.provider.finish(accounts["a"])  # next run of a in 10 min
    started_with_the_application(accounts, "b", "c")
    assert accounts.running() == ["b", "c"]

    accounts.timers.run_all()  # a's run comes due
    assert accounts.running() == ["b", "c"]
    assert accounts.scheduler.is_waiting_turn(AccountId("a"))
    assert accounts.delays() == []  # nothing to wait for but a free slot

    accounts.provider.finish(accounts["c"])
    accounts.give_turns()
    assert accounts.running() == ["a", "b"]


def test_runs_the_user_starts_never_wait(accounts: Accounts) -> None:
    started_with_the_application(accounts, "a", "b")
    accounts.scheduler.enable(accounts["c"])  # "Start" in the window
    accounts.sync.sync_now(accounts["d"])  # "Sync Now"
    assert accounts.running() == ["a", "b", "c", "d"]


def test_runs_the_user_starts_take_a_slot(accounts: Accounts) -> None:
    started_with_the_application(accounts, "a")
    accounts.provider.finish(accounts["a"])
    accounts.scheduler.enable(accounts["b"])
    accounts.scheduler.enable(accounts["c"])
    accounts.timers.run_all()  # a is due
    assert accounts.scheduler.is_waiting_turn(AccountId("a"))


def test_disabling_a_running_account_frees_its_slot(accounts: Accounts) -> None:
    started_with_the_application(accounts, "a", "b", "c")
    accounts.scheduler.disable(AccountId("a"))  # its run goes on, uncounted
    accounts.give_turns()
    assert accounts.running() == ["a", "b", "c"]


def test_disabling_a_waiting_account_takes_it_out_of_the_queue(
    accounts: Accounts,
) -> None:
    started_with_the_application(accounts, "a", "b", "c")
    accounts.scheduler.disable(AccountId("c"))
    accounts.provider.finish(accounts["a"])
    accounts.give_turns()
    assert accounts.running() == ["b"]
    assert not accounts.scheduler.is_waiting_turn(AccountId("c"))


def test_a_run_blocked_by_an_overlap_starts_when_that_run_ends(
    accounts: Accounts,
) -> None:
    started_with_the_application(accounts, "a")
    accounts.provider.finish(accounts["a"])
    accounts.sync.sync_now(accounts["a_team"])  # the user, inside a's folder

    accounts.timers.run_all()  # a is due: refused
    assert accounts.running() == ["a_team"]
    assert accounts.delays() == [60.0]  # the retry, in case it lasts

    accounts.provider.finish(accounts["a_team"])
    accounts.give_turns()  # long before the retry
    assert accounts.running() == ["a"]
    assert accounts.delays() == []  # the retry was cancelled


def test_an_overlap_still_running_is_tried_again_later(accounts: Accounts) -> None:
    started_with_the_application(accounts, "a")
    accounts.provider.finish(accounts["a"])
    accounts.sync.sync_now(accounts["a_team"])
    accounts.timers.run_all()  # refused
    accounts.timers.run_all()  # the retry: still refused
    assert accounts.running() == ["a_team"]
    assert accounts.delays() == [120.0]
    assert accounts.scheduler.failures(AccountId("a")) == 2


def test_other_runs_ending_do_not_start_a_blocked_one_in_a_loop(
    accounts: Accounts,
) -> None:
    started_with_the_application(accounts, "a", "b")
    accounts.provider.finish(accounts["a"])
    accounts.sync.sync_now(accounts["a_team"])
    accounts.timers.run_all()  # a refused, b's run is not due yet
    accounts.provider.finish(accounts["b"])  # an unrelated run ends
    accounts.give_turns()
    assert accounts.running() == ["a_team"]
    assert [d for d in accounts.delays() if d == 0] == []  # no new turn


def test_starting_with_the_application_never_raises(accounts: Accounts) -> None:
    accounts.provider.installed = False
    started_with_the_application(accounts, "a")
    assert accounts.running() == []
    assert accounts.delays() == [60.0]  # tried again later


def test_without_a_limit_every_account_runs(accounts: Accounts) -> None:
    unlimited = Accounts(max_parallel=None)
    started_with_the_application(unlimited, "a", "b", "c", "d")
    assert unlimited.running() == ["a", "b", "c", "d"]


@pytest.mark.parametrize("value", [0, -1])
def test_the_limit_must_allow_a_run(value: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        Accounts(max_parallel=value)


def test_a_waiting_account_the_user_runs_leaves_the_queue(
    accounts: Accounts,
) -> None:
    started_with_the_application(accounts, "a", "b", "c")
    accounts.sync.sync_now(accounts["c"])  # "Sync Now" instead of waiting
    assert not accounts.scheduler.is_waiting_turn(AccountId("c"))

    accounts.provider.finish(accounts["a"])
    accounts.give_turns()
    assert accounts.provider.runs.count(AccountId("c")) == 1


def test_a_blocked_run_started_by_its_retry_leaves_the_queue(
    accounts: Accounts,
) -> None:
    started_with_the_application(accounts, "a")
    accounts.provider.finish(accounts["a"])
    accounts.sync.sync_now(accounts["a_team"])
    accounts.timers.run_all()  # a refused: queued, retry planned
    accounts.provider.statuses.pop(AccountId("a_team"))  # it ended unnoticed

    accounts.timers.run_all()  # the retry starts a
    assert accounts.running() == ["a"]
    assert not accounts.scheduler.is_waiting_turn(AccountId("a"))
