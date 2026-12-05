"""Recent synchronization activity, read without blocking the interface."""

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import AccountId, AccountProfile, ProviderType
from cloudsync_gui.domain.models.activity import ActivityEvent
from cloudsync_gui.presentation.labels import provider_label

type HistoryResult = list[ActivityEvent] | str
type LoadHistory = Callable[
    [ProviderType | None, Callable[[HistoryResult], None]], None
]


class ActivityPage(QWidget):
    """Show the most recently recorded account events."""

    def __init__(
        self,
        load: LoadHistory,
        accounts: Callable[[], list[AccountProfile]],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._load = load
        self._accounts = accounts
        self._generation = 0
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.refresh_button = QPushButton(self.tr("Refresh"))
        self.refresh_button.clicked.connect(self.refresh)
        self.provider_filter = QComboBox()
        self.provider_filter.addItem(self.tr("All services"), None)
        for provider in ProviderType:
            self.provider_filter.addItem(provider_label(provider), provider.value)
        self.provider_filter.currentIndexChanged.connect(self.refresh)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            [
                self.tr("Time"),
                self.tr("Account"),
                self.tr("Service"),
                self.tr("Activity"),
            ]
        )
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        # Time, account and service are short and must stay readable; the
        # message takes the remaining width.
        for column in (0, 1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel(self.tr("Service:")))
        controls.addWidget(self.provider_filter)
        controls.addWidget(self.refresh_button)
        controls.addStretch()
        layout.addLayout(controls)
        layout.addWidget(self.message)
        layout.addWidget(self.table)

    def refresh(self) -> None:
        self._generation += 1
        generation = self._generation
        self.message.setText(self.tr("Loading activity…"))
        value = self.provider_filter.currentData()
        provider = ProviderType(value) if value is not None else None
        self._load(provider, lambda result: self._show_result(generation, result))

    def _show_result(self, generation: int, result: HistoryResult) -> None:
        if generation != self._generation:
            return
        if isinstance(result, str):
            self.table.setRowCount(0)
            self.message.setText(
                self.tr("Could not load activity: {error}").format(error=result)
            )
            return
        names: dict[AccountId, str] = {p.id: p.display_name for p in self._accounts()}
        self.table.setRowCount(len(result))
        for row, event in enumerate(result):
            values = (
                event.occurred_at.astimezone().strftime("%Y-%m-%d %H:%M:%S"),
                names.get(event.account_id, event.account_id),
                provider_label(event.provider),
                event.message,
            )
            for column, value in enumerate(values):
                self.table.setItem(row, column, QTableWidgetItem(value))
        self.message.setText(
            self.tr("Most recent 100 events.")
            if result
            else self.tr("No activity yet.")
        )
