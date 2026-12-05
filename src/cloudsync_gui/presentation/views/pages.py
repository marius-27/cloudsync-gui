"""The pages shown in the main window's content area."""

from enum import IntEnum

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget


class Page(IntEnum):
    """Navigation targets, in sidebar order; each value is the page's index."""

    DASHBOARD = 0
    ACTIVITY = 1
    SETTINGS = 2


class PlaceholderPage(QWidget):
    """A page with a centred message, used until the real page exists."""

    def __init__(self, message: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        label = QLabel(message)
        label.setObjectName("placeholderLabel")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.addWidget(label)

    @property
    def message(self) -> str:
        """The text displayed on the page."""
        label = self.findChild(QLabel, "placeholderLabel")
        return label.text() if label is not None else ""


class SettingsPage(QWidget):
    """Entry point to the application preferences dialog."""

    edit_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.edit_button = QPushButton(self.tr("Application Settings…"))
        self.edit_button.clicked.connect(self.edit_requested.emit)
        layout = QVBoxLayout(self)
        layout.addWidget(self.edit_button, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch()
