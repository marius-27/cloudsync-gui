"""The dashboard: every connected account at a glance (FR-05)."""

from collections import Counter
from collections.abc import Callable, Mapping
from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedLayout,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    AccountStorage,
    SyncStatus,
    TransferProgress,
)
from cloudsync_gui.presentation.labels import provider_label
from cloudsync_gui.presentation.widgets import AccountCard

type StatusOf = Callable[[AccountProfile], SyncStatus]


class DashboardPage(QWidget):
    """One card per account, under a one-line summary.

    Like the cards, the page is a passive view: it re-emits the cards'
    requests with the account's profile and never acts on its own.
    """

    start_requested = Signal(object)
    """Emitted with the AccountProfile the user wants to keep in sync."""
    stop_requested = Signal(object)
    """Emitted with the AccountProfile the user wants to stop."""
    open_folder_requested = Signal(object)
    """Emitted with the AccountProfile whose local folder to show."""
    attention_requested = Signal(object)
    """Emitted with the AccountProfile whose stopped state to fix."""
    start_all_requested = Signal()
    sync_all_requested = Signal()
    stop_all_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._profiles: tuple[AccountProfile, ...] = ()
        self._storage: dict[AccountId, AccountStorage] = {}
        """Kept to show again on cards rebuilt after a settings change."""
        self._earlier_syncs: dict[AccountId, datetime] = {}
        """Last runs recorded before the application started, likewise."""
        self._scheduled: frozenset[AccountId] = frozenset()
        """Accounts the application keeps in sync between engine runs."""
        self.cards: list[AccountCard] = []

        self.empty_label = QLabel(
            self.tr(
                "No cloud accounts connected yet.\nAdd one with File > Add Account."
            )
        )
        self.empty_label.setObjectName("placeholderLabel")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)

        self.summary_label = QLabel()
        self.summary_label.setObjectName("dashboardSummary")
        self.warnings_label = QLabel()
        self.warnings_label.setObjectName("dashboardWarnings")
        self.warnings_label.setWordWrap(True)
        self.warnings_label.setTextFormat(Qt.TextFormat.PlainText)
        self.warnings_label.hide()
        self.start_all_button = QPushButton(self.tr("Start all"))
        self.sync_all_button = QPushButton(self.tr("Sync all now"))
        self.stop_all_button = QPushButton(self.tr("Stop all"))
        self.start_all_button.clicked.connect(self.start_all_requested.emit)
        self.sync_all_button.clicked.connect(self.sync_all_requested.emit)
        self.stop_all_button.clicked.connect(self.stop_all_requested.emit)
        controls = QHBoxLayout()
        for button in (
            self.start_all_button,
            self.sync_all_button,
            self.stop_all_button,
        ):
            controls.addWidget(button)
        controls.addStretch()
        self._cards_layout = QVBoxLayout()
        self._cards_layout.setSpacing(12)
        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.addWidget(self.summary_label)
        content_layout.addWidget(self.warnings_label)
        content_layout.addLayout(controls)
        content_layout.addLayout(self._cards_layout)
        content_layout.addStretch()
        scroll = QScrollArea()
        scroll.setObjectName("dashboardScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)

        self._stack = QStackedLayout(self)
        self._stack.addWidget(self.empty_label)
        self._stack.addWidget(scroll)

    @property
    def showing_accounts(self) -> bool:
        return self._stack.currentIndex() == 1

    def set_global_controls(
        self, *, can_start: bool, can_sync: bool, can_stop: bool
    ) -> None:
        """Reflect the current availability of the global actions."""
        self.start_all_button.setEnabled(can_start)
        self.sync_all_button.setEnabled(can_sync)
        self.stop_all_button.setEnabled(can_stop)

    def show_accounts(
        self, profiles: list[AccountProfile], status_of: StatusOf
    ) -> None:
        """Show ``profiles`` in order; cards are rebuilt only if they changed."""
        if tuple(profiles) != self._profiles:
            self._profiles = tuple(profiles)
            self._rebuild(status_of)
        self._stack.setCurrentIndex(1 if self._profiles else 0)

    def show_status(self, status: SyncStatus) -> None:
        """Bring the account's card up to date; other accounts are left alone."""
        for card in self.cards:
            if card.account.id == status.account_id:
                card.set_status(status)
                self._refresh_warnings()
                break

    def show_progress(
        self, account_id: AccountId, progress: TransferProgress | None
    ) -> None:
        """Show how far the account's transfer is (None: it has ended)."""
        for card in self.cards:
            if card.account.id == account_id:
                card.set_progress(progress)

    def show_storage(self, account_id: AccountId, storage: AccountStorage) -> None:
        """Show what the account's space figures are now."""
        self._storage[account_id] = storage
        for card in self.cards:
            if card.account.id == account_id:
                card.set_storage(storage)

    def show_scheduled(self, account_ids: frozenset[AccountId]) -> None:
        """Which accounts are kept in sync even while no engine runs."""
        self._scheduled = account_ids
        for card in self.cards:
            card.set_scheduled(card.account.id in account_ids)

    def show_earlier_syncs(self, times: Mapping[AccountId, datetime]) -> None:
        """When each account last synchronized before the application started."""
        self._earlier_syncs = dict(times)
        for card in self.cards:
            card.set_earlier_sync(self._earlier_syncs.get(card.account.id))

    def _rebuild(self, status_of: StatusOf) -> None:
        for card in self.cards:
            self._cards_layout.removeWidget(card)
            card.deleteLater()
        self.cards = []
        for profile in self._profiles:
            card = AccountCard(profile.account, status_of(profile))
            card.set_scheduled(profile.id in self._scheduled)
            if profile.id in self._earlier_syncs:
                card.set_earlier_sync(self._earlier_syncs[profile.id])
            if profile.id in self._storage:
                card.set_storage(self._storage[profile.id])
            card.start_requested.connect(
                lambda _id, p=profile: self.start_requested.emit(p)
            )
            card.stop_requested.connect(
                lambda _id, p=profile: self.stop_requested.emit(p)
            )
            card.open_folder_requested.connect(
                lambda _id, p=profile: self.open_folder_requested.emit(p)
            )
            card.attention_requested.connect(
                lambda _id, p=profile: self.attention_requested.emit(p)
            )
            self._cards_layout.addWidget(card)
            self.cards.append(card)
        self.summary_label.setText(self._summary())
        self._refresh_warnings()

    def _refresh_warnings(self) -> None:
        count = sum(bool(card.status.warning_message) for card in self.cards)
        self.warnings_label.setText(
            self.tr(
                "%n account(s) have synchronization warnings. See their cards.",
                "",
                count,
            )
            if count
            else ""
        )
        self.warnings_label.setVisible(count > 0)

    def _summary(self) -> str:
        services = Counter(provider_label(p.provider) for p in self._profiles)
        parts = ", ".join(f"{count} {name}" for name, count in sorted(services.items()))
        return self.tr("%n account(s): {services}", "", len(self._profiles)).format(
            services=parts
        )
