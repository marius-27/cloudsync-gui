"""Lets the user choose which cloud service to connect."""

from collections.abc import Iterable

from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QRadioButton,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import ProviderType
from cloudsync_gui.presentation.labels import provider_description, provider_label


class ProviderSelectionDialog(QDialog):
    """First step of adding an account: pick OneDrive, Google Drive, ...

    Only the services passed in are offered, so the list follows whatever
    providers the application has registered.
    """

    def __init__(
        self,
        providers: Iterable[ProviderType],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("providerSelectionDialog")
        self.setWindowTitle(self.tr("Add Account"))

        self._choices = QButtonGroup(self)
        self.radio_buttons: dict[ProviderType, QRadioButton] = {}

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(self.tr("Choose the cloud service to connect:")))

        for provider in providers:
            button = QRadioButton(provider_label(provider))
            button.setObjectName(f"provider_{provider}")
            description = QLabel(provider_description(provider))
            description.setWordWrap(True)
            description.setIndent(24)
            description.setEnabled(False)

            self._choices.addButton(button)
            self.radio_buttons[provider] = button
            layout.addWidget(button)
            layout.addWidget(description)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            self.tr("Continue")
        )
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

        self._choices.buttonToggled.connect(self._update_continue_button)
        self._update_continue_button()

    @property
    def continue_button(self) -> QPushButton:
        """The button that confirms the choice."""
        return self._buttons.button(QDialogButtonBox.StandardButton.Ok)

    @property
    def selected_provider(self) -> ProviderType | None:
        """The chosen service, or None if nothing is selected yet."""
        for provider, button in self.radio_buttons.items():
            if button.isChecked():
                return provider
        return None

    def _update_continue_button(self) -> None:
        self.continue_button.setEnabled(self.selected_provider is not None)
