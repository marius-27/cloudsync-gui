"""Confirming the first, full two-way synchronization of an account."""

from collections.abc import Callable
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

from cloudsync_gui.domain.models import (
    AccountProfile,
    CompatibilityFailure,
    CompatibilityReport,
    PreviewFailure,
    ProviderType,
    SyncDirection,
    SyncPreview,
)
from cloudsync_gui.presentation.dialogs.compatibility_dialog import (
    compatibility_text,
)
from cloudsync_gui.presentation.labels import preview_summary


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
        *,
        reason: str | None = None,
    ) -> None:
        """``reason``: why the comparison is needed (the account's status),
        shown first when given."""
        super().__init__(parent)
        target = profile.account.sync_target
        self.setWindowTitle(self.tr("Full Comparison"))
        self.setMinimumWidth(520)

        if (
            profile.provider is ProviderType.ONEDRIVE
            and target.direction is not SyncDirection.BIDIRECTIONAL
        ):
            text = self.tr(
                "<p><b>{name}</b> compares this folder with your OneDrive "
                "completely, as OneDrive requires after the chosen folders "
                "changed:</p>"
                "<p>On this computer: <code>{local}</code></p>"
                "<ul>"
                "<li>It still synchronizes in one direction only. "
                "<b>Nothing is deleted.</b></li>"
                "</ul>"
                "<p>This can transfer a lot of data and take a while.</p>"
            )
            understood = self.tr(
                "I understand that this folder and OneDrive are compared again."
            )
        elif profile.provider is ProviderType.ONEDRIVE:
            text = self.tr(
                "<p><b>{name}</b> synchronizes both ways. Its first "
                "synchronization compares this folder with your OneDrive "
                "completely and merges them. This is needed the first time, "
                "again after it synchronized in one direction only, and after "
                "the chosen folders changed:</p>"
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
        if not target.selection.is_everything:
            text += self.tr(
                "<p>Only the chosen folders are compared. Folders left out stay "
                "on this computer and are no longer synchronized.</p>"
            )
        html = text.format(
            name=escape(profile.display_name),
            local=escape(str(target.local_path)),
            remote=escape(str(target.remote_path)),
            backups=escape(str(backup_folder)),
        )
        if reason:
            # Added after formatting: a reason may contain braces.
            html = f"<p>{escape(reason)}</p>{html}"
        self.explanation = QLabel(html)
        self.explanation.setWordWrap(True)
        self.preview_label = QLabel(
            self.tr("Checking what would change (nothing is changed)…")
        )
        self.preview_label.setObjectName("previewSummary")
        self.preview_label.setWordWrap(True)
        self._preview_done = False
        self._cancel_preview: Callable[[], None] | None = None
        self.compatibility_label = QLabel()
        self.compatibility_label.setObjectName("compatibilityResult")
        self.compatibility_label.setWordWrap(True)
        self.compatibility_label.hide()
        self._compatibility_done = True
        """Until a check is started: there may be none for this engine."""
        self._cancel_check: Callable[[], None] | None = None
        self.understood = QCheckBox(understood)

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.start_button = self._buttons.addButton(
            self.tr("Start First Synchronization"),
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.sign_in_button = self._buttons.addButton(
            self.tr("Sign In…"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self.sign_in_button.setAutoDefault(False)
        self.sign_in_button.hide()
        self.sign_in_button.clicked.connect(self._sign_in)
        self._wants_sign_in = False
        self._sign_in_required = False
        cancel = self._buttons.button(QDialogButtonBox.StandardButton.Cancel)
        cancel.setDefault(True)
        self.start_button.setAutoDefault(False)
        self.start_button.setEnabled(False)
        self.understood.toggled.connect(self._update_start_button)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.explanation)
        layout.addWidget(self.preview_label)
        layout.addWidget(self.compatibility_label)
        layout.addWidget(self.understood)
        layout.addStretch()
        layout.addWidget(self._buttons)

    @property
    def confirmed(self) -> bool:
        return self.understood.isChecked()

    @property
    def wants_sign_in(self) -> bool:
        """The dialog was closed to sign in again first."""
        return self._wants_sign_in

    def preview_started(self, cancel: Callable[[], None]) -> None:
        """A dry run is going; ``cancel`` stops it if the dialog closes."""
        self._cancel_preview = cancel

    def show_preview(self, result: SyncPreview | PreviewFailure) -> None:
        """Show what the first run would do, then allow starting it.

        If the dry run failed, the reason is shown; the user may still
        start (the explanation above holds) or cancel. A sign-in that expired
        is the exception: the run would fail the same way, so only signing
        in again is offered.
        """
        self._cancel_preview = None
        self._preview_done = True
        if isinstance(result, PreviewFailure) and result.sign_in_required:
            self._sign_in_required = True
            self.preview_label.setText(escape(result.message))
            self.sign_in_button.show()
            self.sign_in_button.setDefault(True)
        elif isinstance(result, PreviewFailure):
            self.preview_label.setText(
                self.tr("What would change could not be checked: {reason}").format(
                    reason=escape(result.message)
                )
            )
        else:
            self.preview_label.setText(preview_summary(result))
        self._update_start_button()

    def compatibility_started(self, cancel: Callable[[], None]) -> None:
        """A compatibility check is going (D31): starting waits for it too."""
        self._cancel_check = cancel
        self._compatibility_done = False
        self.compatibility_label.setText(
            self.tr("Checking for items that cannot be synchronized…")
        )
        self.compatibility_label.show()
        self._update_start_button()

    def show_compatibility(
        self, result: CompatibilityReport | CompatibilityFailure
    ) -> None:
        """Show the items that would be left out; a failure does not block."""
        self._cancel_check = None
        self._compatibility_done = True
        self.compatibility_label.setText(compatibility_text(result))
        self.compatibility_label.show()
        self._update_start_button()

    def done(self, result: int) -> None:
        for cancel in (self._cancel_preview, self._cancel_check):
            if cancel is not None:
                cancel()
        self._cancel_preview = self._cancel_check = None
        super().done(result)

    def _sign_in(self) -> None:
        self._wants_sign_in = True
        self.reject()

    def _update_start_button(self) -> None:
        self.start_button.setEnabled(
            self._preview_done
            and self._compatibility_done
            and self.confirmed
            and not self._sign_in_required
        )
