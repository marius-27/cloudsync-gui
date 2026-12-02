"""Application preferences currently available to the user."""

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import NotificationPreferences, Theme


class SettingsDialog(QDialog):
    def __init__(
        self,
        theme: Theme,
        notifications: NotificationPreferences | None = None,
        parent: QWidget | None = None,
    ) -> None:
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
        shown = notifications or NotificationPreferences()
        self.notify_errors = QCheckBox(self.tr("Synchronization errors"))
        self.notify_errors.setChecked(shown.errors)
        self.notify_warnings = QCheckBox(self.tr("Synchronization warnings"))
        self.notify_warnings.setChecked(shown.warnings)
        self.notify_completed = QCheckBox(
            self.tr("Synchronizations completed with changes")
        )
        self.notify_completed.setChecked(shown.completed)
        group = QGroupBox(self.tr("Desktop notifications"))
        group_layout = QVBoxLayout(group)
        for box in (self.notify_errors, self.notify_warnings, self.notify_completed):
            group_layout.addWidget(box)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(group)
        layout.addWidget(buttons)

    @property
    def theme(self) -> Theme:
        return Theme(self.theme_choice.currentData())

    @property
    def notifications(self) -> NotificationPreferences:
        return NotificationPreferences(
            errors=self.notify_errors.isChecked(),
            warnings=self.notify_warnings.isChecked(),
            completed=self.notify_completed.isChecked(),
        )
