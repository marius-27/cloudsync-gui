"""A card that summarizes one cloud account and its synchronization."""

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QWidget,
)

from cloudsync_gui.domain.models import (
    AccountStorage,
    CloudAccount,
    SyncState,
    SyncStatus,
    TransferProgress,
)
from cloudsync_gui.presentation.labels import (
    attention_label,
    cloud_storage_label,
    local_storage_label,
    mode_label,
    progress_label,
    provider_label,
    status_label,
    transfers_label,
)

TRANSITIONAL_STATES = frozenset({SyncState.STARTING, SyncState.STOPPING})

INDICATOR_COLOURS = {
    "stopped": "#8a8a8a",
    "busy": "#2f80ed",
    "ok": "#27ae60",
    "warning": "#e67e22",
    "error": "#d64541",
}
"""Readable on light and dark backgrounds alike."""


def indicator_kind(status: SyncStatus) -> str:
    """Which colour the state dot has: the worst news first.

    Being offline or slowed down by the service needs nothing from the user
    (the engine or the scheduler tries again), so it is a warning, even when
    a run failed for it.
    """
    if status.offline or status.rate_limited:
        return "warning"
    if status.state is SyncState.ERROR:
        return "error"
    if status.warning_message:
        return "warning"
    if status.state is SyncState.IDLE:
        return "ok"
    if status.state is SyncState.STOPPED:
        return "stopped"
    return "busy"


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
    attention_requested = Signal(str)
    """Emitted with the account id when the user wants to fix what stopped it
    (sign in again, confirm a full comparison, review deletions)."""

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

        self.mode_label = QLabel(mode_label(account))
        self.mode_label.setObjectName("accountMode")
        self.indicator = QLabel("●")
        self.indicator.setObjectName("accountIndicator")
        self.state_label = QLabel()
        self.state_label.setObjectName("accountState")
        self.last_sync_label = QLabel()
        self.last_sync_label.setObjectName("accountLastSync")
        self.transfers_label = QLabel()
        self.transfers_label.setObjectName("accountTransfers")
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("accountProgress")
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setMaximumHeight(8)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("accountProgressText")
        self.local_storage_label = QLabel()
        self.local_storage_label.setObjectName("accountLocalStorage")
        self.local_storage_label.setWordWrap(True)
        self.cloud_storage_label = QLabel()
        self.cloud_storage_label.setObjectName("accountCloudStorage")
        self.cloud_storage_label.setWordWrap(True)
        self.error_label = QLabel()
        self.error_label.setObjectName("accountError")
        self.error_label.setWordWrap(True)
        self.error_label.setTextFormat(Qt.TextFormat.PlainText)
        self.warning_label = QLabel()
        self.warning_label.setObjectName("accountWarning")
        self.warning_label.setWordWrap(True)
        self.warning_label.setTextFormat(Qt.TextFormat.PlainText)
        self.warning_label.setStyleSheet(f"color: {INDICATOR_COLOURS['warning']};")

        self.toggle_button = QPushButton()
        self.toggle_button.setObjectName("toggleSyncButton")
        self.toggle_button.clicked.connect(self._on_toggle_clicked)
        self.attention_button = QPushButton()
        self.attention_button.setObjectName("attentionButton")
        self.attention_button.clicked.connect(
            lambda: self.attention_requested.emit(self._account.id)
        )
        self.open_folder_button = QPushButton(self.tr("Open folder"))
        self.open_folder_button.setObjectName("openFolderButton")
        self.open_folder_button.clicked.connect(
            lambda: self.open_folder_requested.emit(self._account.id)
        )

        self._build_layout()
        self._earlier_sync: datetime | None = None
        self._scheduled = False
        self.set_status(status)
        self.set_progress(None)
        self.set_storage(AccountStorage())

    @property
    def status(self) -> SyncStatus:
        """The status the card shows."""
        return self._status

    @property
    def account(self) -> CloudAccount:
        """The account this card represents."""
        return self._account

    @property
    def kept_in_sync(self) -> bool:
        """Whether the account synchronizes now or between scheduled runs."""
        return self._status.is_active or self._scheduled

    def set_scheduled(self, scheduled: bool) -> None:
        """Whether the application runs the account's engine again by itself.

        Between two scheduled runs (rclone) no engine runs and the status is
        "stopped", yet the account is kept in sync and can be stopped.
        """
        self._scheduled = scheduled
        self.set_status(self._status)

    def _waiting(self, status: SyncStatus) -> bool:
        return (
            self._scheduled
            and status.state is SyncState.STOPPED
            and not (status.offline or status.rate_limited)
        )

    def set_status(self, status: SyncStatus) -> None:
        """Refresh the card to reflect ``status``."""
        self._status = status
        waiting = self._waiting(status)
        self.state_label.setText(
            self.tr("Waiting for the next check") if waiting else status_label(status)
        )
        kind = indicator_kind(status)
        if waiting and kind == "stopped":
            kind = "ok"
        self.indicator.setProperty("kind", kind)
        self.indicator.setStyleSheet(f"color: {INDICATOR_COLOURS[kind]};")
        self.error_label.setStyleSheet(
            f"color: {INDICATOR_COLOURS[kind]};" if kind in ("error", "warning") else ""
        )
        attention = attention_label(status)
        self.attention_button.setText(attention or "")
        self.attention_button.setVisible(attention is not None)

        # Until the engine reports a run of its own, the last one recorded
        # in the activity history (an engine's status starts empty).
        last_sync = status.last_sync_at or self._earlier_sync
        if last_sync is None:
            self.last_sync_label.setText(self.tr("Last sync: never"))
        else:
            when = last_sync.astimezone().strftime("%Y-%m-%d %H:%M")
            self.last_sync_label.setText(self.tr("Last sync: {when}").format(when=when))

        summary = status.last_transfers
        self.transfers_label.setText(
            "" if summary is None else transfers_label(summary)
        )
        self.transfers_label.setVisible(summary is not None)

        self.error_label.setText(status.error_message or "")
        self.error_label.setVisible(bool(status.error_message))
        self.warning_label.setText(status.warning_message or "")
        self.warning_label.setVisible(bool(status.warning_message))

        self.toggle_button.setText(
            self.tr("Stop") if self.kept_in_sync else self.tr("Start")
        )
        self.toggle_button.setEnabled(status.state not in TRANSITIONAL_STATES)

    def set_earlier_sync(self, when: datetime | None) -> None:
        """Show ``when`` as the last sync while the status has none."""
        self._earlier_sync = when
        self.set_status(self._status)

    def set_progress(self, progress: TransferProgress | None) -> None:
        """Show how far the running transfer is; None hides the bar."""
        self.progress_bar.setVisible(progress is not None)
        self.progress_label.setVisible(progress is not None)
        if progress is None:
            return
        percent = progress.percent
        if percent is None:
            self.progress_bar.setRange(0, 0)  # busy, no known end
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(percent)
        self.progress_label.setText(progress_label(progress))

    def set_storage(self, storage: AccountStorage) -> None:
        """Show the space the account takes here and in the cloud (FR-05)."""
        for label, text in (
            (self.local_storage_label, local_storage_label(storage)),
            (self.cloud_storage_label, cloud_storage_label(storage)),
        ):
            label.setText(text or "")
            label.setVisible(text is not None)

    def _on_toggle_clicked(self) -> None:
        if self.kept_in_sync:
            self.stop_requested.emit(self._account.id)
        else:
            self.start_requested.emit(self._account.id)

    def _build_layout(self) -> None:
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.attention_button)
        buttons.addWidget(self.open_folder_button)
        buttons.addWidget(self.toggle_button)

        layout = QGridLayout(self)
        layout.addWidget(self.name_label, 0, 0)
        layout.addWidget(
            self.provider_label, 0, 1, alignment=Qt.AlignmentFlag.AlignRight
        )
        state = QHBoxLayout()
        state.setSpacing(6)
        state.addWidget(self.indicator)
        state.addWidget(self.state_label)
        state.addStretch()
        layout.addWidget(self.folder_label, 1, 0, 1, 2)
        layout.addWidget(self.mode_label, 2, 0, 1, 2)
        layout.addLayout(state, 3, 0)
        layout.addWidget(
            self.last_sync_label, 3, 1, alignment=Qt.AlignmentFlag.AlignRight
        )
        layout.addWidget(self.progress_bar, 4, 0, 1, 2)
        layout.addWidget(self.progress_label, 5, 0, 1, 2)
        layout.addWidget(self.transfers_label, 6, 0, 1, 2)
        layout.addWidget(self.local_storage_label, 7, 0, 1, 2)
        layout.addWidget(self.cloud_storage_label, 8, 0, 1, 2)
        layout.addWidget(self.error_label, 9, 0, 1, 2)
        layout.addWidget(self.warning_label, 10, 0, 1, 2)
        layout.addLayout(buttons, 11, 0, 1, 2)
