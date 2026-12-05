"""Choosing above how many deletions an account's runs stop (FR-07)."""

from html import escape

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import (
    AccountProfile,
    ProviderType,
    SyncDirection,
    default_deletion_limit,
    deletion_limit_range,
)


class DeletionLimitDialog(QDialog):
    def __init__(self, profile: AccountProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Deletion Limit"))
        self.setMinimumWidth(460)
        provider = profile.provider
        lowest, highest = deletion_limit_range(provider)
        self.limit = QSpinBox()
        self.limit.setRange(lowest, highest)
        self.limit.setValue(profile.account.deletion_limit)
        default = default_deletion_limit(provider)

        if provider is ProviderType.ONEDRIVE:
            # The word agrees with the number ("1 item", "20 de elemente").
            self.limit.valueChanged.connect(self._show_item_suffix)
            self._show_item_suffix(self.limit.value())
            label = self.tr("Stop when one deleted folder held more than:")
            text = self.tr(
                "When a folder deleted on this computer held more items than "
                "this, the OneDrive client stops before deleting it online, "
                "since that is usually a mistake. Files deleted one by one are "
                "not counted. Default: {default}."
            )
        else:
            self.limit.setSuffix(" %")
            label = self.tr("Stop when a run would delete more than:")
            text = self.tr(
                "When a two-way run would delete more than this share of the "
                "files on this computer or in Google Drive, it stops before "
                "deleting anything. Default: {default} %."
            )
            if profile.account.sync_target.direction is not SyncDirection.BIDIRECTIONAL:
                text += " " + self.tr(
                    "This account synchronizes in one direction only, which "
                    "never deletes anything: the limit applies once it "
                    "synchronizes both ways."
                )
        explanation = QLabel(text.format(default=default))
        explanation.setWordWrap(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QFormLayout()
        form.addRow(self.tr("Account:"), QLabel(escape(profile.display_name)))
        form.addRow(label, self.limit)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(explanation)
        layout.addStretch()
        layout.addWidget(buttons)

    @property
    def chosen_limit(self) -> int:
        return self.limit.value()

    def _show_item_suffix(self, value: int) -> None:
        self.limit.setSuffix(self.tr(" item(s)", "", value))
