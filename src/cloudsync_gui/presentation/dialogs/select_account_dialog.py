"""Lets the user pick one of the accounts for an action."""

from collections.abc import Sequence

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import AccountProfile
from cloudsync_gui.presentation.labels import provider_label


class SelectAccountDialog(QDialog):
    """A list of accounts and a button that names the action."""

    def __init__(
        self,
        profiles: Sequence[AccountProfile],
        *,
        title: str,
        prompt: str,
        action: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not profiles:
            raise ValueError("There is no account to choose from")
        self._profiles = list(profiles)
        self.setWindowTitle(title)
        self.setMinimumWidth(420)

        label = QLabel(prompt)
        label.setWordWrap(True)
        self.account_combo = QComboBox()
        for profile in self._profiles:
            self.account_combo.addItem(
                f"{profile.display_name} ({provider_label(profile.provider)})"
            )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.action_button = buttons.addButton(
            action, QDialogButtonBox.ButtonRole.AcceptRole
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(label)
        layout.addWidget(self.account_combo)
        layout.addStretch()
        layout.addWidget(buttons)

    @property
    def selected_profile(self) -> AccountProfile:
        return self._profiles[self.account_combo.currentIndex()]
