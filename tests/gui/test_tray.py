"""Tray actions reuse the window's normal, safe quit workflow."""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QApplication, QSystemTrayIcon
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.presentation.tray import ApplicationTray, status_category
from cloudsync_gui.presentation.views import MainWindow


def test_tray_has_icon_menu_and_reopens_window(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    with patch.object(QSystemTrayIcon, "show") as shown:
        tray = ApplicationTray(window)
    shown.assert_called_once()
    assert not tray.tray.icon().isNull()
    assert tray.tray.contextMenu() is tray.menu
    with patch.object(window, "showNormal") as show:
        tray.show_action.trigger()
        tray.tray.activated.emit(QSystemTrayIcon.ActivationReason.Trigger)
        tray.tray.activated.emit(QSystemTrayIcon.ActivationReason.Context)
    assert show.call_count == 2


def test_tray_quit_uses_existing_window_quit_path(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    with (
        patch.object(QSystemTrayIcon, "show"),
        patch.object(QApplication, "quit") as quit_app,
    ):
        tray = ApplicationTray(window)
        tray.quit_action.trigger()
    quit_app.assert_called_once()


@pytest.mark.parametrize(
    ("status", "scheduled", "expected"),
    [
        (SyncStatus(account_id=AccountId("a")), False, "stopped"),
        (SyncStatus(account_id=AccountId("a")), True, "waiting"),
        (SyncStatus(account_id=AccountId("a"), state=SyncState.IDLE), False, "waiting"),
        (
            SyncStatus(account_id=AccountId("a"), state=SyncState.SYNCING),
            False,
            "working",
        ),
        (
            SyncStatus(account_id=AccountId("a"), warning_message="Skipped"),
            False,
            "warning",
        ),
        (
            SyncStatus(
                account_id=AccountId("a"),
                state=SyncState.ERROR,
                error_message="Failed",
                warning_message="Skipped",
            ),
            False,
            "error",
        ),
    ],
)
def test_tray_account_category(
    status: SyncStatus, scheduled: bool, expected: str
) -> None:
    assert status_category(status, scheduled) == expected


def test_tray_updates_counts_and_icon(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    accounts: list[tuple[SyncStatus, bool]] = []
    with patch.object(QSystemTrayIcon, "show"):
        tray = ApplicationTray(window, lambda: accounts)
    assert tray.tray.toolTip() == "CloudSync GUI: no accounts"
    accounts.extend(
        [
            (SyncStatus(account_id=AccountId("a")), True),
            (
                SyncStatus(
                    account_id=AccountId("b"),
                    state=SyncState.ERROR,
                    error_message="Failed",
                ),
                False,
            ),
        ]
    )
    tray.refresh_status()
    assert "1 with error" in tray.tray.toolTip()
    assert "1 waiting" in tray.tray.toolTip()
    assert not tray.tray.icon().isNull()


def test_close_and_minimize_hide_only_when_tray_is_available(qtbot: QtBot) -> None:
    available = True
    window = MainWindow(tray_available=lambda: available)
    qtbot.addWidget(window)
    window.show()
    with qtbot.assertNotEmitted(window.quit_requested):
        assert not window.close()
    assert not window.isVisible()
    window.showNormal()
    window.showMinimized()
    qtbot.waitUntil(lambda: not window.isVisible())
    available = False
    window.showNormal()
    window.showMinimized()
    qtbot.wait(10)
    assert window.isVisible()
    window.showNormal()
    assert window.close()


def test_explicit_quit_can_close_window_with_tray(qtbot: QtBot) -> None:
    window = MainWindow(tray_available=lambda: True)
    qtbot.addWidget(window)
    window.show()
    with patch.object(QApplication, "quit") as quit_app:
        assert window.request_quit()
    quit_app.assert_called_once()
    assert window.close()


def test_a_quit_decided_elsewhere_closes_instead_of_hiding(
    qtbot: QtBot, onedrive_account: CloudAccount
) -> None:
    """The system asked the application to end (D36): no question, and the
    window waits for the accounts to stop rather than going to the tray."""
    running = [AccountProfile(account=onedrive_account, created_at=datetime.now(UTC))]
    active = True
    window = MainWindow(
        tray_available=lambda: True,
        active_accounts=lambda: running if active else [],
    )
    qtbot.addWidget(window)
    window.show()
    with patch("PySide6.QtWidgets.QMessageBox.question") as question:
        window.quit_without_asking()
        assert not window.close()  # still stopping
    question.assert_not_called()
    assert window.isVisible()
    active = False
    assert window.close()
