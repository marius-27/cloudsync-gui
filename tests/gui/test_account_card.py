"""The reusable account card."""

from datetime import UTC, datetime

import pytest
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    CloudAccount,
    ProviderType,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.presentation.labels import provider_label, state_label
from cloudsync_gui.presentation.widgets import AccountCard


def status(account: CloudAccount, state: SyncState) -> SyncStatus:
    message = "Network unreachable" if state is SyncState.ERROR else None
    return SyncStatus(account_id=account.id, state=state, error_message=message)


@pytest.fixture
def card(qtbot: QtBot, onedrive_account: CloudAccount) -> AccountCard:
    card = AccountCard(onedrive_account, SyncStatus(account_id=onedrive_account.id))
    qtbot.addWidget(card)
    return card


def test_shows_account_details(card: AccountCard) -> None:
    assert card.name_label.text() == "Personal"
    assert card.provider_label.text() == "OneDrive"
    assert card.folder_label.text() == "/home/user/OneDrive"


def test_stopped_account_offers_start(card: AccountCard) -> None:
    assert card.state_label.text() == "Stopped"
    assert card.toggle_button.text() == "Start"
    assert card.toggle_button.isEnabled()
    assert card.last_sync_label.text() == "Last sync: never"
    assert card.error_label.isHidden()


def test_active_account_offers_stop(
    card: AccountCard, onedrive_account: CloudAccount
) -> None:
    card.set_status(status(onedrive_account, SyncState.SYNCING))
    assert card.state_label.text() == "Syncing…"
    assert card.toggle_button.text() == "Stop"


@pytest.mark.parametrize("state", [SyncState.STARTING, SyncState.STOPPING])
def test_button_disabled_while_changing_state(
    card: AccountCard, onedrive_account: CloudAccount, state: SyncState
) -> None:
    card.set_status(status(onedrive_account, state))
    assert not card.toggle_button.isEnabled()


def test_error_is_shown_and_restart_offered(
    card: AccountCard, onedrive_account: CloudAccount
) -> None:
    card.set_status(status(onedrive_account, SyncState.ERROR))
    assert not card.error_label.isHidden()
    assert card.error_label.text() == "Network unreachable"
    assert card.toggle_button.text() == "Start"


def test_shows_last_sync_in_local_time(
    card: AccountCard, onedrive_account: CloudAccount
) -> None:
    synced_at = datetime(2026, 11, 25, 10, 30, tzinfo=UTC)
    card.set_status(
        SyncStatus(
            account_id=onedrive_account.id,
            state=SyncState.IDLE,
            last_sync_at=synced_at,
        )
    )
    expected = synced_at.astimezone().strftime("%Y-%m-%d %H:%M")
    assert card.last_sync_label.text() == f"Last sync: {expected}"


def test_shows_the_run_recorded_before_a_restart_until_a_new_one(
    card: AccountCard, onedrive_account: CloudAccount
) -> None:
    earlier = datetime(2026, 12, 4, 18, 5, tzinfo=UTC)
    card.set_earlier_sync(earlier)
    shown = earlier.astimezone().strftime("%Y-%m-%d %H:%M")
    assert card.last_sync_label.text() == f"Last sync: {shown}"

    card.set_status(status(onedrive_account, SyncState.SYNCING))
    assert card.last_sync_label.text() == f"Last sync: {shown}"

    synced_at = datetime(2026, 12, 5, 9, 30, tzinfo=UTC)
    card.set_status(
        SyncStatus(
            account_id=onedrive_account.id,
            state=SyncState.IDLE,
            last_sync_at=synced_at,
        )
    )
    expected = synced_at.astimezone().strftime("%Y-%m-%d %H:%M")
    assert card.last_sync_label.text() == f"Last sync: {expected}"

    card.set_earlier_sync(None)
    assert card.last_sync_label.text() == f"Last sync: {expected}"


def test_start_click_emits_start_requested(
    qtbot: QtBot, card: AccountCard, onedrive_account: CloudAccount
) -> None:
    with qtbot.waitSignal(card.start_requested) as blocker:
        card.toggle_button.click()
    assert blocker.args == [onedrive_account.id]


def test_stop_click_emits_stop_requested(
    qtbot: QtBot, card: AccountCard, onedrive_account: CloudAccount
) -> None:
    card.set_status(status(onedrive_account, SyncState.IDLE))
    with qtbot.waitSignal(card.stop_requested) as blocker:
        card.toggle_button.click()
    assert blocker.args == [onedrive_account.id]


def test_open_folder_click_emits_request(
    qtbot: QtBot, card: AccountCard, onedrive_account: CloudAccount
) -> None:
    with qtbot.waitSignal(card.open_folder_requested) as blocker:
        card.open_folder_button.click()
    assert blocker.args == [onedrive_account.id]


def test_every_provider_and_state_has_a_label() -> None:
    assert all(provider_label(provider) for provider in ProviderType)
    assert all(state_label(state) for state in SyncState)


def test_shows_nonfatal_warning(
    card: AccountCard, onedrive_account: CloudAccount
) -> None:
    card.set_status(
        SyncStatus(account_id=onedrive_account.id, warning_message="Document skipped")
    )
    assert not card.warning_label.isHidden()
    assert card.warning_label.text() == "Document skipped"


def test_a_scheduled_account_between_runs_offers_stop(
    qtbot: QtBot, card: AccountCard, onedrive_account: CloudAccount
) -> None:
    card.set_scheduled(True)
    assert card.state_label.text() == "Waiting for the next check"
    assert card.indicator.property("kind") == "ok"
    assert card.toggle_button.text() == "Stop"
    with qtbot.waitSignal(card.stop_requested) as stopped:
        card.toggle_button.click()
    assert stopped.args == [onedrive_account.id]
    card.set_scheduled(False)
    assert card.state_label.text() == "Stopped"
    assert card.toggle_button.text() == "Start"


def test_a_scheduled_account_keeps_showing_its_errors(
    card: AccountCard, onedrive_account: CloudAccount
) -> None:
    card.set_scheduled(True)
    card.set_status(status(onedrive_account, SyncState.ERROR))
    assert card.state_label.text() == "Error"
    assert card.indicator.property("kind") == "error"
    assert card.toggle_button.text() == "Stop"  # stops the retries
