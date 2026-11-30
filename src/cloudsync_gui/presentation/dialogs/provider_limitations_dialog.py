"""Limitations of the cloud services and their synchronization engines."""

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QPlainTextEdit,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)


class ProviderLimitationsDialog(QDialog):
    """Explain service-specific behavior before users rely on synchronization."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Cloud Service Limitations"))
        self.resize(650, 460)
        self.tabs = QTabWidget()
        self.tabs.addTab(
            self._text(
                self.tr(
                    "Google Docs, Sheets and Slides are exported to local files. "
                    "The format can be changed under File > Google Document Formats. "
                    "Some native document types cannot be exported "
                    "and may be skipped. Local edits may not be written back as "
                    "native documents; edit them in Google Drive when possible.\n\n"
                    "A local rename or move of an exported Google document in a "
                    "two-way account can delete the original online document and "
                    "create a separate file. Rename or move it in Google Drive "
                    "instead. "
                    "Link files cannot be edited locally; deleting one can delete "
                    "the online document.\n\n"
                    "Google Drive allows duplicate names. The engine may ignore a "
                    "duplicate; check and resolve duplicates in Google Drive. Warnings "
                    "only cover what the engine reports during a run.\n\n"
                    "Shortcuts usually refer to their targets. Permissions, API limits "
                    "and quotas can prevent access or delay synchronization."
                )
            ),
            self.tr("Google Drive"),
        )
        self.tabs.addTab(
            self._text(
                self.tr(
                    "Personal and Business accounts are supported by the client, "
                    "subject to your organization's permissions. Personal Vault is "
                    "not accessible to this client.\n\n"
                    "OneNote notebooks and some other items are not supported by "
                    "the client and may be skipped. Names that violate OneDrive "
                    "rules cannot be uploaded.\n\n"
                    "The application reports some items the client says it skipped, "
                    "but this is not a complete scan of the account. Microsoft Graph "
                    "limits, permissions and quotas can prevent or delay transfers."
                )
            ),
            self.tr("OneDrive"),
        )
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)

    @staticmethod
    def _text(content: str) -> QPlainTextEdit:
        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(content)
        return view
