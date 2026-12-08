"""Application preferences currently available to the user."""

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import Language, NotificationPreferences, Theme
from cloudsync_gui.presentation.localization import (
    AVAILABLE_LANGUAGES,
    LANGUAGE_NAMES,
)


class SettingsDialog(QDialog):
    def __init__(
        self,
        theme: Theme,
        notifications: NotificationPreferences | None = None,
        parent: QWidget | None = None,
        *,
        language: Language = Language.SYSTEM,
        single_instance: bool = True,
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
        self.language_choice = QComboBox()
        self.language_choice.addItem(self.tr("System"), Language.SYSTEM.value)
        listed = [*AVAILABLE_LANGUAGES]
        if language is not Language.SYSTEM and language not in listed:
            listed.append(language)  # saved by another version: keep it
        for option in listed:
            self.language_choice.addItem(LANGUAGE_NAMES[option], option.value)
        self.language_choice.setCurrentIndex(
            self.language_choice.findData(language.value)
        )
        form.addRow(self.tr("Language:"), self.language_choice)
        restart_note = QLabel(
            self.tr("A new language is used after CloudSync GUI restarts.")
        )
        restart_note.setWordWrap(True)
        form.addRow("", restart_note)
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
        self.single_instance_box = QCheckBox(
            self.tr("Run only one copy of CloudSync GUI")
        )
        self.single_instance_box.setChecked(single_instance)
        single_instance_note = QLabel(
            self.tr(
                "Opening the application again shows the window already open "
                "instead of starting a second copy."
            )
        )
        single_instance_note.setWordWrap(True)
        startup = QGroupBox(self.tr("Startup"))
        startup_layout = QVBoxLayout(startup)
        startup_layout.addWidget(self.single_instance_box)
        startup_layout.addWidget(single_instance_note)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(group)
        layout.addWidget(startup)
        layout.addWidget(buttons)

    @property
    def theme(self) -> Theme:
        return Theme(self.theme_choice.currentData())

    @property
    def language(self) -> Language:
        return Language(self.language_choice.currentData())

    @property
    def single_instance(self) -> bool:
        return self.single_instance_box.isChecked()

    @property
    def notifications(self) -> NotificationPreferences:
        return NotificationPreferences(
            errors=self.notify_errors.isChecked(),
            warnings=self.notify_warnings.isChecked(),
            completed=self.notify_completed.isChecked(),
        )
