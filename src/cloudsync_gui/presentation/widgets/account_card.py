"""A card that summarizes one cloud account and its synchronization."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QWidget,
)

from cloudsync_gui.domain.models import CloudAccount, SyncState, SyncStatus
from cloudsync_gui.presentation.labels import provider_label, state_label

TRANSITIONAL_STATES = frozenset({SyncState.STARTING, SyncState.STOPPING})


class AccountCard(QFrame):
    """Shows an account and its status, and asks to start or stop it.

    The card is a passive view: it never starts anything itself. It emits a
    signal carrying the account id, and whoever owns the card decides what
    to do. This keeps the widget reusable and free of application logic.
    """

    start_requested = Signal(str)
    """Emitted with the account id when the user asks to start syncing."""
    stop_requested = Signal(str)
    """Emitted with the account id when the user asks to stop syncing."""
    open_folder_requested = Signal(str)
    """Emitted with the account id when the user wants to see the local folder."""

    def __init__(
        self,
        account: CloudAccount,
        status: SyncStatus,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("accountCard")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._account = account

        self.name_label = QLabel(account.display_name)
        self.name_label.setObjectName("accountName")
        font = self.name_label.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() * 1.15)
        self.name_label.setFont(font)

        self.provider_label = QLabel(provider_label(account.provider))
        self.provider_label.setObjectName("accountProvider")

        self.folder_label = QLabel(str(account.sync_target.local_path))
        self.folder_label.setObjectName("accountFolder")
        self.folder_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )

        self.state_label = QLabel()
        self.state_label.setObjectName("accountState")
        self.last_sync_label = QLabel()
        self.last_sync_label.setObjectName("accountLastSync")
        self.error_label = QLabel()
        self.error_label.setObjectName("accountError")
        self.error_label.setWordWrap(True)
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)

        self.toggle_button = QPushButton()
        self.toggle_button.setObjectName("toggleSyncButton")
        self.toggle_button.clicked.connect(self._on_toggle_clicked)
        self.open_folder_button = QPushButton(self.tr("Open folder"))
        self.open_folder_button.setObjectName("openFolderButton")
        self.open_folder_button.clicked.connect(
            lambda: self.open_folder_requested.emit(self._account.id)
        )

        self._build_layout()
        self.set_status(status)

    @property
    def account(self) -> CloudAccount:
        """The account this card represents."""
        return self._account

    def set_status(self, status: SyncStatus) -> None:
        """Refresh the card to reflect ``status``."""
        self._status = status
        self.state_label.setText(state_label(status.state))

        if status.last_sync_at is None:
            self.last_sync_label.setText(self.tr("Last sync: never"))
        else:
            when = status.last_sync_at.astimezone().strftime("%Y-%m-%d %H:%M")
            self.last_sync_label.setText(self.tr("Last sync: {when}").format(when=when))

        message = status.error_message or status.warning_message
        self.error_label.setText(message or "")
        self.error_label.setVisible(message is not None)

        self.toggle_button.setText(
            self.tr("Stop") if status.is_active else self.tr("Start")
        )
        self.toggle_button.setEnabled(status.state not in TRANSITIONAL_STATES)

    def _on_toggle_clicked(self) -> None:
        if self._status.is_active:
            self.stop_requested.emit(self._account.id)
        else:
            self.start_requested.emit(self._account.id)

    def _build_layout(self) -> None:
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.open_folder_button)
        buttons.addWidget(self.toggle_button)

        layout = QGridLayout(self)
        layout.addWidget(self.name_label, 0, 0)
        layout.addWidget(
            self.provider_label, 0, 1, alignment=Qt.AlignmentFlag.AlignRight
        )
        layout.addWidget(self.folder_label, 1, 0, 1, 2)
        layout.addWidget(self.state_label, 2, 0)
        layout.addWidget(
            self.last_sync_label, 2, 1, alignment=Qt.AlignmentFlag.AlignRight
        )
        layout.addWidget(self.error_label, 3, 0, 1, 2)
        layout.addLayout(buttons, 4, 0, 1, 2)
