"""The watchdog monitor on real folders (inotify), delivered on the Qt thread."""

import errno
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from pytestqt.qtbot import QtBot
from watchdog.observers.api import ObservedWatch
from watchdog.observers.inotify import InotifyObserver

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.infrastructure.watching import WatchdogChangeMonitor

WORK = AccountId("google-work")
HOME = AccountId("google-home")


class Reports:
    def __init__(self) -> None:
        self.accounts: list[AccountId] = []
        self.by_user: list[bool] = []
        self.threads: set[threading.Thread] = set()

    def __call__(self, account_id: AccountId, surely_by_user: bool) -> None:
        self.accounts.append(account_id)
        self.by_user.append(surely_by_user)
        self.threads.add(threading.current_thread())


@pytest.fixture
def reports() -> Reports:
    return Reports()


@pytest.fixture
def monitor(reports: Reports) -> Iterator[WatchdogChangeMonitor]:
    monitor = WatchdogChangeMonitor(reports)
    yield monitor
    monitor.shutdown()


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    folder = tmp_path / "Drive"
    (folder / "Documents").mkdir(parents=True)
    (folder / "Documents" / "notes.txt").write_text("first")
    return folder


def settle(qtbot: QtBot) -> None:
    """Long enough for watchdog to pass on events (it holds them ~0.5 s to
    pair moves). ``watch`` itself needs none: it sets up the whole tree."""
    qtbot.wait(800)


def changed_after(
    qtbot: QtBot, reports: Reports, action: object, account: AccountId = WORK
) -> None:
    reports.accounts.clear()
    assert callable(action)
    action()
    qtbot.waitUntil(lambda: account in reports.accounts, timeout=5000)


@pytest.mark.parametrize(
    "change",
    [
        "edit_in_place",
        "new_file",
        "delete",
        "rename",
        "new_subfolder",
        "touch",
    ],
)
def test_changes_anywhere_in_the_tree_are_reported(
    qtbot: QtBot,
    monitor: WatchdogChangeMonitor,
    reports: Reports,
    folder: Path,
    change: str,
) -> None:
    notes = folder / "Documents" / "notes.txt"
    actions = {
        "edit_in_place": lambda: notes.write_text("second"),
        "new_file": lambda: (folder / "Documents" / "new.txt").write_text("n"),
        "delete": notes.unlink,
        "rename": lambda: notes.rename(notes.with_name("renamed.txt")),
        "new_subfolder": lambda: (folder / "Documents" / "Photos").mkdir(),
        "touch": lambda: notes.touch(),
    }
    assert monitor.watch(WORK, folder)
    changed_after(qtbot, reports, actions[change])


def test_files_in_subfolders_created_later_are_reported(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    deep = folder / "Projects" / "2026"
    deep.mkdir(parents=True)
    settle(qtbot)

    changed_after(qtbot, reports, lambda: (deep / "plan.txt").write_text("p"))


def test_reports_arrive_on_the_qt_thread(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    changed_after(qtbot, reports, lambda: (folder / "a.txt").write_text("a"))
    assert reports.threads == {threading.main_thread()}


def test_many_changes_are_handed_over_as_few_reports(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    for number in range(300):
        (folder / f"copy-{number}.txt").write_text("x")
    settle(qtbot)
    assert 1 <= len(reports.accounts) < 30


def test_reading_a_file_is_not_a_change(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    (folder / "Documents" / "notes.txt").read_text()
    list(folder.iterdir())
    settle(qtbot)
    assert reports.accounts == []


def test_engine_partial_files_alone_are_not_changes(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    partial = folder / "report.pdf.3f2a1b9c.partial"
    partial.write_text("downloading")
    partial.unlink()
    settle(qtbot)
    assert reports.accounts == []

    # Its rename to the final name is a change like any other.
    partial.write_text("done")
    reports.accounts.clear()
    partial.rename(folder / "report.pdf")
    qtbot.waitUntil(lambda: WORK in reports.accounts, timeout=5000)


def test_each_account_is_reported_for_its_own_folder(
    qtbot: QtBot,
    monitor: WatchdogChangeMonitor,
    reports: Reports,
    folder: Path,
    tmp_path: Path,
) -> None:
    other = tmp_path / "Home"
    other.mkdir()
    assert monitor.watch(WORK, folder)
    assert monitor.watch(HOME, other)

    changed_after(qtbot, reports, lambda: (other / "h.txt").write_text("h"), HOME)
    assert WORK not in reports.accounts


def test_unwatched_accounts_are_no_longer_reported(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    monitor.unwatch(WORK)
    (folder / "after.txt").write_text("a")
    settle(qtbot)
    assert reports.accounts == []
    assert monitor.watching() == []


def test_a_change_not_yet_delivered_is_dropped_by_unwatching(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    (folder / "late.txt").write_text("l")
    time.sleep(1.5)  # handed over by watchdog, but the Qt loop has not run
    monitor.unwatch(WORK)
    settle(qtbot)
    assert reports.accounts == []


def test_watching_another_folder_replaces_the_first(
    qtbot: QtBot,
    monitor: WatchdogChangeMonitor,
    reports: Reports,
    folder: Path,
    tmp_path: Path,
) -> None:
    moved = tmp_path / "Moved"
    moved.mkdir()
    assert monitor.watch(WORK, folder)
    assert monitor.watch(WORK, folder)  # the same folder again: kept
    assert monitor.watch(WORK, moved)

    (folder / "old.txt").write_text("o")
    settle(qtbot)
    assert reports.accounts == []
    changed_after(qtbot, reports, lambda: (moved / "new.txt").write_text("n"))


def test_a_removed_folder_can_be_unwatched(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    shutil.rmtree(folder)
    qtbot.waitUntil(lambda: WORK in reports.accounts, timeout=5000)
    monitor.unwatch(WORK)
    assert monitor.watching() == []


def test_a_missing_folder_is_not_watched(
    monitor: WatchdogChangeMonitor, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    assert not monitor.watch(WORK, tmp_path / "unmounted")
    assert monitor.watching() == []
    assert "not a folder" in caplog.text


def test_the_inotify_limit_is_reported_not_raised(
    reports: Reports, folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    class LimitedObserver(InotifyObserver):
        def schedule(self, *args: object, **kwargs: object) -> ObservedWatch:
            raise OSError(errno.ENOSPC, "inotify watch limit reached")

    monitor = WatchdogChangeMonitor(reports, observer_factory=LimitedObserver)
    try:
        assert not monitor.watch(WORK, folder)
        assert "inotify watch limit reached" in caplog.text
        assert monitor.watching() == []
    finally:
        monitor.shutdown()


def test_shutdown_ends_watchdog_threads(reports: Reports, folder: Path) -> None:
    before = set(threading.enumerate())
    monitor = WatchdogChangeMonitor(reports)
    assert monitor.watch(WORK, folder)
    monitor.shutdown()
    assert not [t for t in set(threading.enumerate()) - before if t.is_alive()]
    assert monitor.watching() == []


@pytest.mark.parametrize(
    "change",
    ["edit_in_place", "new_file", "rename", "touch", "rename_folder"],
)
def test_changes_only_a_user_makes_are_marked_as_such(
    qtbot: QtBot,
    monitor: WatchdogChangeMonitor,
    reports: Reports,
    folder: Path,
    change: str,
) -> None:
    notes = folder / "Documents" / "notes.txt"
    actions: dict[str, Callable[[], object]] = {
        "edit_in_place": lambda: notes.write_text("second"),
        "new_file": lambda: (folder / "new.txt").write_text("n"),
        "rename": lambda: notes.rename(notes.with_name("renamed.txt")),
        "touch": lambda: notes.touch(),
        "rename_folder": lambda: (folder / "Documents").rename(folder / "Docs"),
    }
    assert monitor.watch(WORK, folder)
    actions[change]()
    # However many reports it takes, one of them says so.
    qtbot.waitUntil(lambda: any(reports.by_user), timeout=5000)


@pytest.mark.parametrize(
    "change", ["download", "download_into_a_new_folder", "delete", "new_folder"]
)
def test_changes_the_engine_makes_too_are_not_marked(
    qtbot: QtBot,
    monitor: WatchdogChangeMonitor,
    reports: Reports,
    folder: Path,
    change: str,
) -> None:
    def download(into: Path) -> None:
        # As rclone writes a file (checked with rclone v1.76.0).
        partial = into / "report.pdf.3f2a1b9c.partial"
        partial.write_text("from the cloud")
        partial.rename(into / "report.pdf")

    def download_into_a_new_folder() -> None:
        # Renamed before watchdog watches the new folder: it then reports
        # the file itself, as found there.
        (folder / "Year").mkdir()
        download(folder / "Year")

    actions = {
        "download": lambda: download(folder),
        "download_into_a_new_folder": download_into_a_new_folder,
        "delete": (folder / "Documents" / "notes.txt").unlink,
        "new_folder": lambda: (folder / "Photos").mkdir(),
    }
    assert monitor.watch(WORK, folder)
    changed_after(qtbot, reports, actions[change])
    settle(qtbot)
    assert not any(reports.by_user)


def test_one_users_change_among_many_marks_the_report(
    qtbot: QtBot, monitor: WatchdogChangeMonitor, reports: Reports, folder: Path
) -> None:
    assert monitor.watch(WORK, folder)
    (folder / "Documents" / "notes.txt").unlink()
    (folder / "letter.txt").write_text("dear")  # same report, not yet taken
    time.sleep(1.0)  # both handed over before the Qt loop runs
    settle(qtbot)
    assert reports.by_user == [True]
