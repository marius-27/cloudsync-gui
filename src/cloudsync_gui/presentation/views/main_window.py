"""The application's main window."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QMainWindow,
    QMessageBox,
    QWidget,
)

DEFAULT_SIZE = QSize(960, 640)
MINIMUM_SIZE = QSize(720, 480)


class MainWindow(QMainWindow):
    """Hosts the menu bar, the central content and the status bar.

    The central content is a placeholder until dashboard navigation is added.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("mainWindow")
        self.setMinimumSize(MINIMUM_SIZE)
        self.resize(DEFAULT_SIZE)

        self.quit_action = self._create_quit_action()
        self.about_action = self._create_about_action()
        self._build_menus()
        self._build_central_widget()
        self.statusBar().showMessage(self.tr("Ready"))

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

    def _build_central_widget(self) -> None:
        placeholder = QLabel(self.tr("No cloud accounts connected yet."))
        placeholder.setObjectName("emptyStateLabel")
        placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCentralWidget(placeholder)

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
