"""Confirming a run that deletes more than the account's deletion limit."""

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


class DeletionPastLimitDialog(QDialog):
    """Explains why a run stopped at the deletion limit and asks whether
    the deletions are wanted (D23).

    It is the only way a run past the limit starts. Cancel is the default
    button, and the delete button stays disabled until the user ticks that
    the files are to be deleted. Only one run goes past the limit.
    """

    def __init__(
        self,
        profile: AccountProfile,
        reason: str,
        backup_folder: Path,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Delete Past the Limit?"))
        self.setMinimumWidth(520)

        if profile.provider is ProviderType.ONEDRIVE:
            where = self.tr(
                "<li>Items deleted from OneDrive go to the OneDrive recycle bin."
                "</li><li>Items deleted from this computer go to the desktop's "
                "trash.</li>"
            )
        else:
            where = self.tr(
                "<li>Files deleted from Google Drive go to its trash.</li>"
                "<li>Files deleted from this computer are moved to "
                "<code>{backups}</code>.</li>"
            ).format(backups=escape(str(backup_folder)))
        text = self.tr(
            "<p><b>{name}</b>: {reason}</p>"
            "<p>If these files were removed on purpose, one synchronization can "
            "carry out the deletions anyway:</p>"
            "<ul>{where}<li>Later synchronizations stop at the limit again.</li>"
            "</ul>"
            "<p>If you are not sure, cancel and check both folders first.</p>"
        )
        self.explanation = QLabel(
            text.format(
                name=escape(profile.display_name),
                reason=escape(reason),
                where=where,
            )
        )
        self.explanation.setWordWrap(True)
        self.understood = QCheckBox(
            self.tr("These files were removed on purpose; carry out the deletions.")
        )

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.delete_button = self._buttons.addButton(
            self.tr("Delete and Synchronize"),
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        cancel = self._buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setDefault(True)
        self.delete_button.setAutoDefault(False)
        self.delete_button.setEnabled(False)
        self.understood.toggled.connect(self.delete_button.setEnabled)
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
