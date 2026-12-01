"""A system tray entry for reopening and quitting CloudSync GUI."""

from PySide6.QtCore import QObject
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon

from cloudsync_gui.presentation.views.main_window import MainWindow


class ApplicationTray(QObject):
    """Keep the tray and its menu alive with the main window."""

    def __init__(self, window: MainWindow) -> None:
        super().__init__(window)
        self._window = window
        icon = QIcon.fromTheme("folder-sync")
        if icon.isNull():
            icon = QApplication.style().standardIcon(
                QStyle.StandardPixmap.SP_DriveNetIcon
            )
        self.menu = QMenu(window)
        self.show_action = self.menu.addAction(self.tr("Show CloudSync GUI"))
        self.show_action.triggered.connect(self.show_window)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction(self.tr("Quit"))
        self.quit_action.triggered.connect(window.request_quit)

        self.tray = QSystemTrayIcon(icon, window)
        self.tray.setToolTip(self.tr("CloudSync GUI"))
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        # Qt can register the visible icon if a tray becomes available later.
        self.tray.show()

    def show_window(self) -> None:
        self._window.showNormal()
        self._window.raise_()
        self._window.activateWindow()

    def _activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_window()
