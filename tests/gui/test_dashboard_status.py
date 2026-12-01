"""Each account's synchronization status on its dashboard card, live."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    SyncDirection,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.presentation.labels import mode_label
from cloudsync_gui.presentation.views import MainWindow
from cloudsync_gui.presentation.widgets import AccountCard
from cloudsync_gui.presentation.widgets.account_card import indicator_kind

FINISHED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def profile(account: CloudAccount) -> AccountProfile:
    return AccountProfile(account=account, created_at=FINISHED)


def status(account: CloudAccount, **changes: object) -> SyncStatus:
    return replace(SyncStatus(account_id=account.id), **changes)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("changes", "kind"),
    [
        ({}, "stopped"),
        ({"state": SyncState.STARTING}, "busy"),
        ({"state": SyncState.SYNCING}, "busy"),
        ({"state": SyncState.IDLE}, "ok"),
        ({"state": SyncState.IDLE, "warning_message": "Duplicate"}, "warning"),
        ({"state": SyncState.ERROR, "error_message": "Failed"}, "error"),
    ],
)
def test_the_state_dot(
    onedrive_account: CloudAccount, changes: dict[str, object], kind: str
) -> None:
    assert indicator_kind(status(onedrive_account, **changes)) == kind


def test_how_each_service_synchronizes(
    onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    assert mode_label(onedrive_account) == (
        "Two-way · continuous; checks online every 5 min"
    )
    google = replace(
        google_account,
        sync_target=replace(
            google_account.sync_target,
            direction=SyncDirection.DOWNLOAD_ONLY,
            interval_seconds=600,
        ),
    )
    assert mode_label(google) == "Download only · every 10 min and after local changes"


@pytest.mark.parametrize(
    ("flag", "text"),
    [
        ("sign_in_required", "Sign In…"),
        ("reconciliation_required", "Review First Synchronization…"),
        ("deletion_limit_exceeded", "Review Deletions…"),
    ],
)
def test_a_stopped_account_offers_its_fix(
    qtbot: QtBot, google_account: CloudAccount, flag: str, text: str
) -> None:
    card = AccountCard(google_account, status(google_account))
    qtbot.addWidget(card)
    assert card.attention_button.isHidden()
    card.set_status(
        status(google_account, state=SyncState.ERROR, error_message="x", **{flag: True})
    )
    assert not card.attention_button.isHidden()
    assert card.attention_button.text() == text
    with qtbot.waitSignal(card.attention_requested) as asked:
        card.attention_button.click()
    assert asked.args == [google_account.id]
    card.set_status(status(google_account))
    assert card.attention_button.isHidden()


def test_engine_reports_reach_the_right_card(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    profiles = [profile(onedrive_account), profile(google_account)]
    window = MainWindow(list_accounts=lambda: profiles)
    qtbot.addWidget(window)
    first, second = window.dashboard.cards

    window.show_status(
        status(google_account, state=SyncState.IDLE, last_sync_at=FINISHED)
    )
    assert second.state_label.text() == "Up to date"
    assert second.indicator.property("kind") == "ok"
    when = FINISHED.astimezone().strftime("%Y-%m-%d %H:%M")
    assert second.last_sync_label.text() == f"Last sync: {when}"
    assert first.state_label.text() == "Stopped"

    window.show_status(
        status(onedrive_account, state=SyncState.ERROR, error_message="Offline <x>")
    )
    assert first.error_label.text() == "Offline <x>"
    assert first.indicator.property("kind") == "error"


def test_the_fix_button_asks_the_window(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    window = MainWindow(
        list_accounts=lambda: [owner],
        status_of=lambda p: status(
            google_account,
            state=SyncState.ERROR,
            error_message="x",
            sign_in_required=True,
        ),
    )
    qtbot.addWidget(window)
    with qtbot.waitSignal(window.attention_requested) as asked:
        window.dashboard.cards[0].attention_button.click()
    assert asked.args == [owner]


def test_warnings_are_summarized_and_removed_with_their_account(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    first, second = profile(onedrive_account), profile(google_account)
    profiles = [first, second]
    window = MainWindow(list_accounts=lambda: profiles)
    qtbot.addWidget(window)
    dashboard = window.dashboard
    assert dashboard.warnings_label.isHidden()

    window.show_status(status(onedrive_account, warning_message="Skipped <file>"))
    window.show_status(
        status(
            google_account,
            state=SyncState.ERROR,
            error_message="Offline",
            warning_message="Duplicate name",
        )
    )
    assert dashboard.warnings_label.text().startswith("2 account(s)")
    assert dashboard.cards[1].error_label.text() == "Offline"
    assert dashboard.cards[1].warning_label.text() == "Duplicate name"

    window.show_status(status(onedrive_account))
    assert dashboard.warnings_label.text().startswith("1 account(s)")
    profiles.remove(second)
    window.refresh_dashboard()
    assert dashboard.warnings_label.isHidden()
