"""Confirming the first, full two-way synchronization of an account."""

from html import escape
from pathlib import Path

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import AccountProfile, ProviderType


class ReconciliationDialog(QDialog):
    """Explains the initial reconciliation and asks for explicit consent.

    It is the only way such a run starts (FR-03: resync operations are
    confirmed). Cancel is the default button, and the start button stays
    disabled until the user ticks that they have read what will happen.
    """

    def __init__(
        self,
        profile: AccountProfile,
        backup_folder: Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        target = profile.account.sync_target
        self.setWindowTitle(self.tr("First Two-Way Synchronization"))
        self.setMinimumWidth(520)

        if profile.provider is ProviderType.ONEDRIVE:
            text = self.tr(
                "<p><b>{name}</b> synchronizes both ways. Its first "
                "synchronization compares this folder with your OneDrive "
                "completely and merges them. This is needed the first time, "
                "and again after it synchronized in one direction only:</p>"
                "<p>On this computer: <code>{local}</code><br>"
                "In OneDrive: everything</p>"
                "<ul>"
                "<li>Files found on only one side are copied to the other: "
                "<b>every file in this folder is uploaded</b>. "
                "<b>Nothing is deleted.</b></li>"
                "<li>Where the same file differs, the OneDrive version is kept, "
                "and the version from this computer is kept beside it as "
                "<code>name-computer-safeBackup-1.ext</code> (also uploaded)."
                "</li>"
                "</ul>"
                "<p>This can transfer a lot of data and take a while.</p>"
            )
            understood = self.tr(
                "I understand that this folder and OneDrive are merged."
            )
        else:
            text = self.tr(
                "<p><b>{name}</b> synchronizes both ways. Before regular "
                "synchronization can start, these folders are compared "
                "completely and merged. This is needed the first time, and "
                "again after signing in anew or choosing other folders:</p>"
                "<p>On this computer: <code>{local}</code><br>"
                "In Google Drive: <code>{remote}</code></p>"
                "<ul>"
                "<li>Files found on only one side are copied to the other. "
                "<b>Nothing is deleted.</b></li>"
                "<li>Where the same file differs, the more recently changed "
                "version is kept on both sides. A replaced version from this "
                "computer is moved to <code>{backups}</code>; a replaced online "
                "version stays in Google Drive's version history.</li>"
                "</ul>"
                "<p>This can transfer a lot of data and take a while.</p>"
            )
            understood = self.tr(
                "I understand that differing files are replaced by the newer one."
            )
        self.explanation = QLabel(
            text.format(
                name=escape(profile.display_name),
                local=escape(str(target.local_path)),
                remote=escape(str(target.remote_path)),
                backups=escape(str(backup_folder)),
            )
        )
        self.explanation.setWordWrap(True)
        self.understood = QCheckBox(understood)

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.start_button = self._buttons.addButton(
            self.tr("Start First Synchronization"),
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        cancel = self._buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setDefault(True)
        self.start_button.setAutoDefault(False)
        self.start_button.setEnabled(False)
        self.understood.toggled.connect(self.start_button.setEnabled)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.explanation)
        layout.addWidget(self.understood)
        layout.addStretch()
        layout.addWidget(self._buttons)

    @property
    def confirmed(self) -> bool:
        return self.understood.isChecked()
