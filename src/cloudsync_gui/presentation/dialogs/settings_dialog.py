"""Application preferences currently available to the user."""

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import Theme


class SettingsDialog(QDialog):
    def __init__(self, theme: Theme, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Application Settings"))
        self.setMinimumWidth(360)
        self.theme_choice = QComboBox()
        for value, label in (
            (Theme.SYSTEM, self.tr("System")),
            (Theme.LIGHT, self.tr("Light")),
            (Theme.DARK, self.tr("Dark")),
        ):
            self.theme_choice.addItem(label, value.value)
        self.theme_choice.setCurrentIndex(self.theme_choice.findData(theme.value))
        form = QFormLayout()
        form.addRow(self.tr("Theme:"), self.theme_choice)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    @property
    def theme(self) -> Theme:
        return Theme(self.theme_choice.currentData())
