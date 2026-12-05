"""A system tray entry for reopening and quitting CloudSync GUI."""

from collections import Counter
from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QStyle, QSystemTrayIcon

from cloudsync_gui.domain.models import SyncState, SyncStatus
from cloudsync_gui.presentation.views.main_window import MainWindow

type TrayAccount = tuple[SyncStatus, bool]


def status_category(status: SyncStatus, scheduled: bool) -> str:
    """The worst condition of one account, including scheduled idle accounts."""
    if status.offline or status.rate_limited:
        return "warning"  # nothing to do: it is tried again
    if status.state is SyncState.ERROR:
        return "error"
    if status.warning_message:
        return "warning"
    if status.state in (SyncState.STARTING, SyncState.SYNCING, SyncState.STOPPING):
        return "working"
    if status.is_active or scheduled:
        return "waiting"
    return "stopped"


_COLOURS = {
    "error": "#d64541",
    "warning": "#e67e22",
    "working": "#2f80ed",
    "waiting": "#27ae60",
    "stopped": "#8a8a8a",
}


class ApplicationTray(QObject):
    """Keep the tray and its menu alive with the main window."""

    def __init__(
        self, window: MainWindow, accounts: Callable[[], list[TrayAccount]] = list
    ) -> None:
        super().__init__(window)
        self._window = window
        self._accounts = accounts
        icon = QApplication.windowIcon()
        if icon.isNull():
            icon = QIcon.fromTheme("folder-sync")
        if icon.isNull():
            icon = QApplication.style().standardIcon(
                QStyle.StandardPixmap.SP_DriveNetIcon
            )
        self._base_icon = icon
        self.menu = QMenu(window)
        self.show_action = self.menu.addAction(self.tr("Show CloudSync GUI"))
        self.show_action.triggered.connect(self.show_window)
        self.menu.addSeparator()
        self.quit_action = self.menu.addAction(self.tr("Quit"))
        self.quit_action.triggered.connect(window.request_quit)

        self.tray = QSystemTrayIcon(icon, window)
        self.refresh_status()
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._activated)
        # Qt can register the visible icon if a tray becomes available later.
        self.tray.show()

    def refresh_status(self) -> None:
        counts = Counter(
            status_category(status, scheduled) for status, scheduled in self._accounts()
        )
        category = next((name for name in _COLOURS if counts[name]), "stopped")
        labels: dict[str, Callable[[int], str]] = {
            "error": lambda n: self.tr("%n with error(s)", "", n),
            "warning": lambda n: self.tr("%n with warning(s)", "", n),
            "working": lambda n: self.tr("%n working", "", n),
            "waiting": lambda n: self.tr("%n waiting", "", n),
            "stopped": lambda n: self.tr("%n stopped", "", n),
        }
        details = ", ".join(
            label(counts[name]) for name, label in labels.items() if counts[name]
        )
        self.tray.setToolTip(
            self.tr("CloudSync GUI: {details}").format(details=details)
            if details
            else self.tr("CloudSync GUI: no accounts")
        )
        pixmap = self._base_icon.pixmap(32, 32)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("white"), 1.5))
        painter.setBrush(QColor(_COLOURS[category]))
        painter.drawEllipse(19, 19, 12, 12)
        painter.end()
        self.tray.setIcon(QIcon(pixmap))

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
