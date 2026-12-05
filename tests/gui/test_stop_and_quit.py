"""Stopping synchronizations from the window, and quitting safely."""

from collections.abc import Callable, Iterator
from unittest.mock import patch

import pytest
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import AccountProfile
from cloudsync_gui.presentation.dialogs import SelectAccountDialog
from cloudsync_gui.presentation.views import MainWindow
from tests.gui.test_remove_account_dialog import PROFILES

type WindowFactory = Callable[[list[AccountProfile]], MainWindow]


@pytest.fixture
def window_with(qtbot: QtBot) -> Iterator[WindowFactory]:
    """Windows that are made idle before they are closed.

    The windows are closed here rather than by pytest-qt, whose own clean-up
    runs before fixtures end: a window still showing running accounts would
    open a real confirmation dialog and wait forever.
    """
    made: list[tuple[MainWindow, list[AccountProfile]]] = []

    def make(running: list[AccountProfile]) -> MainWindow:
        current = list(running)
        window = MainWindow(
            list_accounts=lambda: PROFILES, active_accounts=lambda: current
        )
        made.append((window, current))
        return window

    yield make
    for window, current in made:
        current.clear()
        window.close()
        window.deleteLater()


def test_stop_without_running_accounts_explains(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with([])
    with (
        patch.object(QMessageBox, "information") as information,
        qtbot.assertNotEmitted(window.stop_sync_requested),
    ):
        window.stop_sync_action.trigger()
    information.assert_called_once()


def test_single_running_account_is_stopped_without_asking(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with([PROFILES[1]])
    with qtbot.waitSignal(window.stop_sync_requested) as blocker:
        window.stop_sync_action.trigger()
    assert blocker.args == [PROFILES[1]]


def test_only_running_accounts_are_offered(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with(list(PROFILES))
    offered: list[int] = []

    def choose(self: SelectAccountDialog) -> int:
        offered.append(self.account_combo.count())
        self.account_combo.setCurrentIndex(1)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(SelectAccountDialog, "exec", choose),
        qtbot.waitSignal(window.stop_sync_requested) as blocker,
    ):
        window.stop_sync_action.trigger()
    assert offered == [2]
    assert blocker.args == [PROFILES[1]]


def test_quit_without_running_accounts_quits_at_once(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with([])
    with (
        patch.object(QApplication, "quit") as quit_app,
        patch.object(QMessageBox, "question") as question,
    ):
        window.quit_action.trigger()
    quit_app.assert_called_once()
    question.assert_not_called()


def test_quit_while_syncing_asks_and_defaults_to_no(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with([PROFILES[0]])
    with (
        patch.object(QApplication, "quit") as quit_app,
        patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ) as question,
        qtbot.assertNotEmitted(window.quit_requested),
    ):
        window.quit_action.trigger()
    quit_app.assert_not_called()
    assert question.call_args.args[-1] is QMessageBox.StandardButton.No


def test_confirmed_quit_hands_over_the_clean_stop(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with([PROFILES[0]])
    with (
        patch.object(QApplication, "quit") as quit_app,
        patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ),
        qtbot.waitSignal(window.quit_requested),
    ):
        window.quit_action.trigger()
    quit_app.assert_not_called()


def test_closing_the_window_while_syncing_is_confirmed(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with([PROFILES[0]])
    event = QCloseEvent()
    with patch.object(
        QMessageBox, "question", return_value=QMessageBox.StandardButton.No
    ):
        window.closeEvent(event)
    assert not event.isAccepted()


def test_closing_the_window_when_idle_is_allowed(
    qtbot: QtBot, window_with: WindowFactory
) -> None:
    window = window_with([])
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted()


def test_scheduled_accounts_between_runs_can_be_stopped(qtbot: QtBot) -> None:
    # Kept in sync by the scheduler, but no run is going right now.
    window = MainWindow(
        list_accounts=lambda: PROFILES,
        active_accounts=list,
        stoppable_accounts=lambda: [PROFILES[0]],
    )
    qtbot.addWidget(window)
    with qtbot.waitSignal(window.stop_sync_requested) as blocker:
        window.stop_sync_action.trigger()
    assert blocker.args == [PROFILES[0]]

    # Nothing is running, so quitting needs no confirmation.
    with (
        patch.object(QMessageBox, "question") as question,
        patch.object(QApplication, "quit") as quit_application,
    ):
        assert window.request_quit()
    question.assert_not_called()
    quit_application.assert_called_once()


def quitting_window(
    qtbot: QtBot, running: list[AccountProfile], *, tray: bool = False
) -> MainWindow:
    """A shown window whose running accounts are ``running``, as it changes."""
    window = MainWindow(
        list_accounts=lambda: PROFILES,
        active_accounts=lambda: list(running),
        tray_available=lambda: tray,
    )
    qtbot.addWidget(window)
    window.show()
    return window


def close(window: MainWindow) -> bool:
    """Whether the window lets itself be closed now."""
    event = QCloseEvent()
    window.closeEvent(event)
    return event.isAccepted()


def test_a_window_closed_while_quitting_stays_until_the_engines_stop(
    qtbot: QtBot,
) -> None:
    """Closing the window confirms quitting; it closes once all have stopped."""
    running = [PROFILES[0]]
    window = quitting_window(qtbot, running)
    with (
        patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ),
        qtbot.waitSignal(window.quit_requested),
    ):
        assert not close(window)  # the engines are still stopping

    with patch.object(QMessageBox, "question") as asked_again:
        assert not close(window)
    asked_again.assert_not_called()  # quitting is already decided

    running.clear()  # every engine has stopped
    assert close(window)


def test_quitting_decided_elsewhere_closes_without_asking_or_hiding(
    qtbot: QtBot,
) -> None:
    """The system asked the application to end (SIGTERM): no question, and
    never to the tray, but not before the engines have stopped."""
    running = [PROFILES[0]]
    window = quitting_window(qtbot, running, tray=True)
    window.quit_without_asking()
    with patch.object(QMessageBox, "question") as asked:
        assert not close(window)
        assert window.isVisible()  # not hidden to the tray
        running.clear()
        assert close(window)
    asked.assert_not_called()
