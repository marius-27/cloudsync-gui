"""The main window."""

from collections.abc import Callable
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import AccountProfile, ProviderType
from cloudsync_gui.presentation.dialogs import AccountWizard, ProviderSelectionDialog
from cloudsync_gui.presentation.themes import Theme
from cloudsync_gui.presentation.views import MainWindow
from cloudsync_gui.presentation.views.main_window import DEFAULT_SIZE, MINIMUM_SIZE
from cloudsync_gui.presentation.views.pages import Page


@pytest.fixture
def window(qtbot: QtBot) -> MainWindow:
    window = MainWindow()
    qtbot.addWidget(window)
    return window


def test_has_default_and_minimum_size(window: MainWindow) -> None:
    assert window.size() == DEFAULT_SIZE
    assert window.minimumSize() == MINIMUM_SIZE


def choose(provider: ProviderType) -> Callable[[ProviderSelectionDialog], int]:
    def pick(dialog: ProviderSelectionDialog) -> int:
        dialog.radio_buttons[provider].click()
        return QDialog.DialogCode.Accepted.value

    return pick


def test_add_account_emits_new_profile(qtbot: QtBot, window: MainWindow) -> None:
    with (
        patch.object(
            ProviderSelectionDialog, "exec", choose(ProviderType.GOOGLE_DRIVE)
        ),
        patch.object(AccountWizard, "exec", return_value=QDialog.DialogCode.Accepted),
        qtbot.waitSignal(window.account_created) as blocker,
    ):
        window.add_account_action.trigger()

    profile, client = blocker.args
    assert client is None
    assert isinstance(profile, AccountProfile)
    assert profile.provider is ProviderType.GOOGLE_DRIVE
    assert profile.display_name == "Google Drive"


@pytest.mark.parametrize("cancelled", ["chooser", "wizard"])
def test_cancelling_adds_nothing(
    qtbot: QtBot, window: MainWindow, cancelled: str
) -> None:
    chooser = (
        patch.object(
            ProviderSelectionDialog, "exec", return_value=QDialog.DialogCode.Rejected
        )
        if cancelled == "chooser"
        else patch.object(
            ProviderSelectionDialog, "exec", choose(ProviderType.ONEDRIVE)
        )
    )
    with (
        chooser,
        patch.object(AccountWizard, "exec", return_value=QDialog.DialogCode.Rejected),
        qtbot.assertNotEmitted(window.account_created),
    ):
        window.add_account_action.trigger()


def test_has_file_view_and_help_menus(window: MainWindow) -> None:
    titles = [action.text() for action in window.menuBar().actions()]
    assert titles == ["&File", "&View", "&Help"]


def test_starts_on_dashboard(window: MainWindow) -> None:
    assert window.current_page is Page.DASHBOARD
    assert window.sidebar.currentRow() == Page.DASHBOARD


def test_sidebar_lists_every_page_in_order(window: MainWindow) -> None:
    titles = [window.sidebar.item(row).text() for row in range(window.sidebar.count())]
    assert titles == ["Dashboard", "Activity", "Settings"]
    assert window.pages.count() == len(Page)


@pytest.mark.parametrize("page", list(Page))
def test_navigate_to_shows_page(window: MainWindow, page: Page) -> None:
    window.navigate_to(page)
    assert window.current_page is page
    assert window.sidebar.currentRow() == page


def test_clicking_sidebar_switches_page(window: MainWindow) -> None:
    window.show()
    item = window.sidebar.item(Page.SETTINGS)
    rect = window.sidebar.visualItemRect(item)
    QTest.mouseClick(
        window.sidebar.viewport(), Qt.MouseButton.LeftButton, pos=rect.center()
    )
    assert window.current_page is Page.SETTINGS


def test_dashboard_shows_empty_state(window: MainWindow) -> None:
    page = window.pages.widget(Page.DASHBOARD)
    assert page is window.dashboard
    assert not window.dashboard.showing_accounts
    assert "No cloud accounts connected yet." in window.dashboard.empty_label.text()


def test_status_bar_says_ready(window: MainWindow) -> None:
    assert window.statusBar().currentMessage() == "Ready"


def test_quit_action_quits_the_application(qtbot: QtBot) -> None:
    # The action is connected when the window is built, so patch before that.
    with patch("PySide6.QtWidgets.QApplication.quit") as quit_app:
        window = MainWindow()
        qtbot.addWidget(window)
        window.quit_action.trigger()
    quit_app.assert_called_once()


def test_about_action_opens_about_box(window: MainWindow) -> None:
    with patch("PySide6.QtWidgets.QMessageBox.about") as about:
        window.about_action.trigger()
    about.assert_called_once()
    assert "CloudSync GUI" in about.call_args.args[2]


def test_system_theme_is_checked_at_start(window: MainWindow) -> None:
    assert window.theme_actions[Theme.SYSTEM].isChecked()


def test_theme_menu_switches_palette(
    qtbot: QtBot, qapp: QApplication, window: MainWindow
) -> None:
    with qtbot.waitSignal(window.theme_changed) as blocker:
        window.theme_actions[Theme.DARK].trigger()

    assert blocker.args == [Theme.DARK]
    assert window.theme_actions[Theme.DARK].isChecked()
    assert not window.theme_actions[Theme.SYSTEM].isChecked()
    assert qapp.palette().window().color().lightness() < 100
