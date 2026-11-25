"""Changing an account's synchronization direction, consequences first."""

from html import escape

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import (
    AccountProfile,
    RiskLevel,
    SyncDirection,
    direction_change_risks,
    needs_confirmation,
)
from cloudsync_gui.presentation.dialogs.account_wizard import direction_labels


class DirectionDialog(QDialog):
    """Lets the user pick a new direction after seeing what it implies.

    A change that can delete or overwrite files is accepted only after the
    user ticks that they understand it.
    """

    def __init__(self, profile: AccountProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profile = profile
        self._current = profile.account.sync_target.direction
        self.setWindowTitle(self.tr("Synchronization Direction"))
        self.setMinimumWidth(500)

        labels = direction_labels()
        self.direction_combo = QComboBox()
        for direction, label in labels.items():
            self.direction_combo.addItem(label, direction.value)
        self.direction_combo.setCurrentIndex(list(labels).index(self._current))

        self.consequences = QLabel()
        self.consequences.setWordWrap(True)
        self.understood = QCheckBox(
            self.tr("I understand that files can be deleted or overwritten.")
        )

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.change_button = self._buttons.addButton(
            self.tr("Change Direction"), QDialogButtonBox.ButtonRole.AcceptRole
        )
        cancel = self._buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setDefault(True)
        self.change_button.setAutoDefault(False)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)

        form = QFormLayout()
        form.addRow(self.tr("Account:"), QLabel(escape(profile.display_name)))
        form.addRow(self.tr("Now:"), QLabel(labels[self._current]))
        form.addRow(self.tr("New direction:"), self.direction_combo)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.consequences)
        layout.addWidget(self.understood)
        layout.addStretch()
        layout.addWidget(self._buttons)

        self.direction_combo.currentIndexChanged.connect(self._update)
        self.understood.toggled.connect(self._update)
        self._update()

    @property
    def selected_direction(self) -> SyncDirection:
        # Qt hands item data back as a plain str.
        return SyncDirection(str(self.direction_combo.currentData()))

    @property
    def confirmed(self) -> bool:
        return not self.understood.isHidden() and self.understood.isChecked()

    def _update(self) -> None:
        new = self.selected_direction
        risks = direction_change_risks(self._profile.provider, self._current, new)
        dangerous = needs_confirmation(risks)
        if new is self._current:
            self.consequences.setText(self.tr("This is the current direction."))
        else:
            items = "".join(
                f"<li><b>{escape(risk.message)}</b></li>"
                if risk.level is RiskLevel.DANGER
                else f"<li>{escape(risk.message)}</li>"
                for risk in risks
            )
            self.consequences.setText(
                self.tr("What changes:")
                + f"<ul>{items}</ul>"
                + self.tr("It applies from the next time the account synchronizes.")
            )
        self.understood.setVisible(dangerous)
        if not dangerous:
            self.understood.setChecked(False)
        self.change_button.setEnabled(
            new is not self._current and (not dangerous or self.understood.isChecked())
        )
