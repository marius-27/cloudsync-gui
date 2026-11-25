"""Confirms which account to remove, and says exactly what that means."""

from collections.abc import Callable, Sequence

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

from cloudsync_gui.domain.models import AccountProfile, ProviderType
from cloudsync_gui.presentation.labels import provider_label

type RevokeCheck = Callable[[ProviderType], bool]


class RemoveAccountDialog(QDialog):
    """Lets the user pick an account and confirm its removal.

    Cancel is the default button: pressing Enter by reflex removes nothing.
    """

    def __init__(
        self,
        profiles: Sequence[AccountProfile],
        *,
        can_revoke: RevokeCheck,
        manage_access_urls: dict[ProviderType, str],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        if not profiles:
            raise ValueError("There is no account to remove")
        self._profiles = list(profiles)
        self._can_revoke = can_revoke
        self._manage_access_urls = manage_access_urls
        self.setWindowTitle(self.tr("Remove Account"))
        self.setMinimumWidth(480)

        self.account_combo = QComboBox()
        for profile in self._profiles:
            self.account_combo.addItem(
                f"{profile.display_name} ({provider_label(profile.provider)})"
            )
        self.explanation = QLabel()
        self.explanation.setWordWrap(True)
        self.revoke_check = QCheckBox()
        self.revoke_check.setChecked(True)
        self.manual_access = QLabel()
        self.manual_access.setWordWrap(True)
        self.manual_access.setOpenExternalLinks(True)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.remove_button = buttons.addButton(
            self.tr("Remove Account"), QDialogButtonBox.ButtonRole.DestructiveRole
        )
        self.remove_button.setAutoDefault(False)
        cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setDefault(True)
        cancel.setFocus()
        self.remove_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QFormLayout()
        form.addRow(self.tr("Account:"), self.account_combo)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.explanation)
        layout.addWidget(self.revoke_check)
        layout.addWidget(self.manual_access)
        layout.addStretch()
        layout.addWidget(buttons)

        self.account_combo.currentIndexChanged.connect(self._describe)
        self._describe()

    @property
    def selected_profile(self) -> AccountProfile:
        return self._profiles[self.account_combo.currentIndex()]

    @property
    def revoke_access(self) -> bool:
        # isHidden, not isVisible: this is read after the dialog has closed.
        return not self.revoke_check.isHidden() and self.revoke_check.isChecked()

    def _describe(self) -> None:
        profile = self.selected_profile
        service = provider_label(profile.provider)
        self.explanation.setText(
            self.tr(
                "The sign-in and settings of <b>{name}</b> are deleted from this "
                "computer.<br><br><b>No file is deleted.</b> The folder {folder} "
                "stays as it is, and everything in {service} stays online."
            ).format(
                name=profile.display_name,
                folder=profile.account.sync_target.local_path,
                service=service,
            )
        )
        revocable = self._can_revoke(profile.provider)
        self.revoke_check.setText(
            self.tr("Also cancel CloudSync GUI's access to {service}").format(
                service=service
            )
        )
        self.revoke_check.setVisible(revocable)
        url = self._manage_access_urls.get(profile.provider)
        self.manual_access.setVisible(not revocable and url is not None)
        if url is not None:
            self.manual_access.setText(
                self.tr(
                    "{service} access cannot be cancelled from here. You can "
                    'remove it on <a href="{url}">your account page</a>.'
                ).format(service=service, url=url)
            )
