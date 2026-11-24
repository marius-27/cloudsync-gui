"""The application's main window."""

from PySide6.QtCore import QSize
from PySide6.QtGui import QAction, QKeySequence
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

from cloudsync_gui.presentation.views.pages import Page, PlaceholderPage

DEFAULT_SIZE = QSize(960, 640)
MINIMUM_SIZE = QSize(720, 480)
SIDEBAR_WIDTH = 180


class MainWindow(QMainWindow):
    """Hosts the menu bar, the navigation sidebar, the pages and the status bar."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("mainWindow")
        self.setMinimumSize(MINIMUM_SIZE)
        self.resize(DEFAULT_SIZE)

        self.quit_action = self._create_quit_action()
        self.about_action = self._create_about_action()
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
        file_menu.addAction(self.quit_action)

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
            QListWidgetItem(title, self.sidebar)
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
