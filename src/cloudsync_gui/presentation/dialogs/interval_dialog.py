"""Choosing how often an account checks the cloud for changes."""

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
    MAXIMUM_SYNC_INTERVAL,
    AccountProfile,
    ProviderType,
    minimum_sync_interval,
)


def interval_spin_box(provider: ProviderType, seconds: int) -> QSpinBox:
    """Whole minutes, from the service's minimum up to one day."""
    box = QSpinBox()
    box.setRange(minimum_sync_interval(provider) // 60, MAXIMUM_SYNC_INTERVAL // 60)
    box.setSuffix(" min")
    box.setValue(seconds // 60)
    return box


class IntervalDialog(QDialog):
    def __init__(self, profile: AccountProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Synchronization Interval"))
        self.setMinimumWidth(440)
        self.minutes = interval_spin_box(
            profile.provider, profile.account.sync_target.interval_seconds
        )
        explanation = QLabel(
            self.tr(
                "How often the cloud is checked for changes. Changes made on this "
                "computer are sent as soon as they are noticed. The new interval "
                "applies the next time synchronization starts."
            )
        )
        explanation.setWordWrap(True)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        form = QFormLayout()
        form.addRow(self.tr("Account:"), QLabel(escape(profile.display_name)))
        form.addRow(self.tr("Check the cloud every:"), self.minutes)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(explanation)
        layout.addStretch()
        layout.addWidget(buttons)

    @property
    def seconds(self) -> int:
        return self.minutes.value() * 60
