"""The result of checking an account's items before synchronizing (D31)."""

from collections.abc import Callable
from html import escape

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import (
    AccountProfile,
    CompatibilityFailure,
    CompatibilityReport,
)
from cloudsync_gui.presentation.labels import (
    compatibility_scope,
    compatibility_summary,
)


def compatibility_text(result: CompatibilityReport | CompatibilityFailure) -> str:
    """A check's outcome as rich text; a failure says nothing is known."""
    if isinstance(result, CompatibilityFailure):
        text = QCoreApplication.translate(
            "CompatibilityDialog", "The items could not be checked: {reason}"
        )
        return text.format(reason=escape(result.message))
    return compatibility_summary(result)


class CompatibilityDialog(QDialog):
    """Shows what a compatibility check found; it only ever reads."""

    def __init__(self, profile: AccountProfile, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(
            self.tr("Compatibility Check: {name}").format(name=profile.display_name)
        )
        self.setMinimumSize(520, 360)
        self._cancel: Callable[[], None] | None = None

        self.result_label = QLabel(self.tr("Checking the items (nothing is changed)…"))
        self.result_label.setObjectName("compatibilityResult")
        self.result_label.setWordWrap(True)
        self.result_label.setTextFormat(Qt.TextFormat.RichText)
        self.result_label.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.result_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.result_label)

        self.scope_label = QLabel(compatibility_scope(profile.provider))
        self.scope_label.setWordWrap(True)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(scroll, stretch=1)
        layout.addWidget(self.scope_label)
        layout.addWidget(buttons)

    def check_started(self, cancel: Callable[[], None]) -> None:
        """A check is going; ``cancel`` stops it if the dialog closes."""
        self._cancel = cancel

    def show_result(self, result: CompatibilityReport | CompatibilityFailure) -> None:
        self._cancel = None
        self.result_label.setText(compatibility_text(result))

    def done(self, result: int) -> None:
        if self._cancel is not None:
            self._cancel()
            self._cancel = None
        super().done(result)
