"""The application's main window."""

from PySide6.QtCore import QSize, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from cloudsync_gui.domain.models import ProviderType
from cloudsync_gui.presentation.dialogs import ProviderSelectionDialog
from cloudsync_gui.presentation.labels import provider_label
from cloudsync_gui.presentation.themes import Theme, apply_theme
from cloudsync_gui.presentation.views.pages import Page, PlaceholderPage

DEFAULT_SIZE = QSize(960, 640)
MINIMUM_SIZE = QSize(720, 480)
SIDEBAR_WIDTH = 180
SIDEBAR_ITEM_HEIGHT = 36


class MainWindow(QMainWindow):
    """Hosts the menu bar, the navigation sidebar, the pages and the status bar."""

    add_account_requested = Signal(str)
    """Emitted with the chosen ProviderType value after the user picks a service."""
    theme_changed = Signal(str)
    """Emitted with the Theme value after the user picks a theme."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("mainWindow")
        self.setMinimumSize(MINIMUM_SIZE)
        self.resize(DEFAULT_SIZE)

        self.add_account_action = self._create_add_account_action()
        self.quit_action = self._create_quit_action()
        self.about_action = self._create_about_action()
        self.theme_actions = self._create_theme_actions()
        self._build_menus()

        self.sidebar = QListWidget()
        self.pages = QStackedWidget()
        self._build_navigation()

        self.statusBar().showMessage(self.tr("Ready"))
        self.navigate_to(Page.DASHBOARD)

    @property
    def current_page(self) -> Page:
        """The page currently displayed."""
        return Page(self.pages.currentIndex())

    def navigate_to(self, page: Page) -> None:
        """Show ``page`` and select it in the sidebar."""
        self.sidebar.setCurrentRow(page)

    def choose_provider(self) -> None:
        """Ask which cloud service to connect, then announce the choice."""
        dialog = ProviderSelectionDialog(list(ProviderType), self)
        if dialog.exec() != ProviderSelectionDialog.DialogCode.Accepted:
            return
        provider = dialog.selected_provider
        if provider is None:
            return

        self.add_account_requested.emit(provider)
        self.statusBar().showMessage(
            self.tr("Connecting {provider} accounts is not available yet.").format(
                provider=provider_label(provider)
            )
        )

    def _create_add_account_action(self) -> QAction:
        action = QAction(self.tr("&Add Account…"), self)
        action.setShortcut(QKeySequence.StandardKey.New)
        action.triggered.connect(self.choose_provider)
        return action

    def set_theme(self, theme: Theme) -> None:
        """Apply ``theme`` to the application and tick it in the menu."""
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, theme)
        self.theme_actions[theme].setChecked(True)
        self.theme_changed.emit(theme)

    def _create_theme_actions(self) -> dict[Theme, QAction]:
        names = {
            Theme.SYSTEM: self.tr("&System"),
            Theme.LIGHT: self.tr("&Light"),
            Theme.DARK: self.tr("&Dark"),
        }
        group = QActionGroup(self)
        group.setExclusive(True)
        actions: dict[Theme, QAction] = {}
        for theme in Theme:
            action = QAction(names[theme], group)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked, t=theme: self.set_theme(t))
            actions[theme] = action
        actions[Theme.SYSTEM].setChecked(True)
        return actions

    def _create_quit_action(self) -> QAction:
        action = QAction(self.tr("&Quit"), self)
        action.setShortcut(QKeySequence.StandardKey.Quit)
        action.triggered.connect(QApplication.quit)
        return action

    def _create_about_action(self) -> QAction:
        action = QAction(self.tr("&About CloudSync GUI"), self)
        action.triggered.connect(self._show_about)
        return action

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        file_menu.addAction(self.add_account_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        view_menu = self.menuBar().addMenu(self.tr("&View"))
        theme_menu = view_menu.addMenu(self.tr("&Theme"))
        for action in self.theme_actions.values():
            theme_menu.addAction(action)

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        help_menu.addAction(self.about_action)

    def _build_navigation(self) -> None:
        entries = {
            Page.DASHBOARD: (
                self.tr("Dashboard"),
                self.tr("No cloud accounts connected yet."),
            ),
            Page.ACTIVITY: (
                self.tr("Activity"),
                self.tr("Synchronization history will appear here."),
            ),
            Page.SETTINGS: (
                self.tr("Settings"),
                self.tr("Application settings will appear here."),
            ),
        }
        for page in Page:
            title, message = entries[page]
            item = QListWidgetItem(title, self.sidebar)
            item.setSizeHint(QSize(0, SIDEBAR_ITEM_HEIGHT))
            self.pages.addWidget(PlaceholderPage(message))

        self.sidebar.setObjectName("navigationSidebar")
        self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
        self.sidebar.currentRowChanged.connect(self.pages.setCurrentIndex)

        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(container)

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            self.tr("About CloudSync GUI"),
            self.tr(
                "<b>CloudSync GUI</b> {version}<br>"
                "Sync OneDrive and Google Drive on Linux.<br>"
                "Licensed under the GPL-3.0."
            ).format(version=QApplication.applicationVersion()),
        )
