"""The activity page shows saved events and loading failures."""

from collections.abc import Callable
from datetime import UTC, datetime

from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import CloudAccount, ProviderType
from cloudsync_gui.domain.models.activity import ActivityEvent
from cloudsync_gui.presentation.views.activity import ActivityPage, HistoryResult
from cloudsync_gui.presentation.views.main_window import MainWindow
from cloudsync_gui.presentation.views.pages import Page


def test_navigation_loads_recent_events(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    event = ActivityEvent(
        occurred_at=datetime(2026, 12, 1, tzinfo=UTC),
        account_id=google_account.id,
        provider=ProviderType.GOOGLE_DRIVE,
        kind="sync.completed",
        message="2 uploaded <file>",
    )
    window = MainWindow(load_history=lambda _provider, done: done([event]))
    qtbot.addWidget(window)
    window.navigate_to(Page.ACTIVITY)
    table = window.activity_page.table
    assert table.rowCount() == 1
    account, service, message = (table.item(0, column) for column in (1, 2, 3))
    assert account is not None and account.text() == google_account.id
    assert service is not None and service.text() == "Google Drive"
    assert message is not None and message.text() == "2 uploaded <file>"


def test_refresh_empty_error_and_out_of_order_results(qtbot: QtBot) -> None:
    callbacks: list[Callable[[HistoryResult], None]] = []

    def load(
        _provider: ProviderType | None, done: Callable[[HistoryResult], None]
    ) -> None:
        callbacks.append(done)

    page = ActivityPage(load, list)
    qtbot.addWidget(page)
    page.refresh()
    page.refresh()
    callbacks[1]("unavailable")
    callbacks[0]([])
    assert "unavailable" in page.message.text()
    assert page.table.rowCount() == 0
    page.refresh()
    callbacks[2]([])
    assert page.message.text() == "No activity yet."


def test_changing_provider_loads_filter_and_ignores_old_response(qtbot: QtBot) -> None:
    calls: list[tuple[ProviderType | None, Callable[[HistoryResult], None]]] = []

    def load(
        provider: ProviderType | None, done: Callable[[HistoryResult], None]
    ) -> None:
        calls.append((provider, done))

    page = ActivityPage(load, list)
    qtbot.addWidget(page)
    page.refresh()
    page.provider_filter.setCurrentIndex(1)
    assert calls[0][0] is None
    assert calls[1][0] is ProviderType.ONEDRIVE
    calls[1][1]([])
    calls[0][1]("old error")
    assert page.message.text() == "No activity yet."
    page.provider_filter.setCurrentIndex(2)
    assert calls[2][0] is ProviderType.GOOGLE_DRIVE


def test_short_columns_show_their_whole_text(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    event = ActivityEvent(
        occurred_at=datetime(2026, 12, 1, tzinfo=UTC),
        account_id=google_account.id,
        provider=ProviderType.GOOGLE_DRIVE,
        kind="sync.completed",
        message="A long synchronization summary " * 4,
    )
    window = MainWindow(load_history=lambda _provider, done: done([event]))
    qtbot.addWidget(window)
    window.resize(700, 400)
    window.show()
    window.navigate_to(Page.ACTIVITY)
    table = window.activity_page.table
    for column in (0, 1, 2):
        item = table.item(0, column)
        assert item is not None
        needed = table.fontMetrics().horizontalAdvance(item.text())
        assert table.columnWidth(column) >= needed
