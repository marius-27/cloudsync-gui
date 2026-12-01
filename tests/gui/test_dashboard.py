"""Every connected account at a glance (FR-05)."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.application.accounts.observed import ObservedAccountRepository
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    SyncState,
    SyncStatus,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.presentation.views import MainWindow


def profile(account: CloudAccount) -> AccountProfile:
    return AccountProfile(account=account, created_at=datetime(2026, 12, 1, tzinfo=UTC))


def window_with(
    qtbot: QtBot,
    profiles: list[AccountProfile],
    status_of: object = None,
) -> MainWindow:
    window = MainWindow(
        list_accounts=lambda: list(profiles),
        status_of=status_of,  # type: ignore[arg-type]
    )
    qtbot.addWidget(window)
    return window


def test_one_card_per_account_with_a_summary(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    profiles = [profile(onedrive_account), profile(google_account)]
    window = window_with(
        qtbot,
        profiles,
        lambda p: SyncStatus(account_id=p.id, state=SyncState.IDLE),
    )
    dashboard = window.dashboard
    assert dashboard.showing_accounts
    assert [card.account for card in dashboard.cards] == [
        onedrive_account,
        google_account,
    ]
    assert dashboard.summary_label.text() == "2 account(s): 1 Google Drive, 1 OneDrive"
    card = dashboard.cards[1]
    assert card.provider_label.text() == "Google Drive"
    assert card.folder_label.text() == str(google_account.sync_target.local_path)
    assert card.toggle_button.text() == "Stop"  # the status given at start


def test_cards_ask_the_window_to_start_and_stop(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    window = window_with(qtbot, [owner])
    card = window.dashboard.cards[0]
    with qtbot.waitSignal(window.start_sync_requested) as started:
        card.toggle_button.click()
    assert started.args == [owner]
    card.set_status(SyncStatus(account_id=owner.id, state=SyncState.IDLE))
    with qtbot.waitSignal(window.stop_sync_requested) as stopped:
        card.toggle_button.click()
    assert stopped.args == [owner]


def test_cards_are_rebuilt_only_when_accounts_change(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    profiles = [profile(onedrive_account)]
    window = window_with(qtbot, profiles)
    first = window.dashboard.cards[0]
    window.refresh_dashboard()
    assert window.dashboard.cards[0] is first

    profiles.append(profile(google_account))
    window.refresh_dashboard()
    assert len(window.dashboard.cards) == 2

    renamed = replace(profiles[0].account, display_name="Renamed")
    profiles[0] = replace(profiles[0], account=renamed)
    window.refresh_dashboard()
    assert window.dashboard.cards[0].name_label.text() == "Renamed"

    profiles.clear()
    window.refresh_dashboard()
    assert not window.dashboard.showing_accounts


def test_open_folder(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    here = replace(
        google_account,
        sync_target=replace(google_account.sync_target, local_path=tmp_path),
    )
    window = window_with(qtbot, [profile(here)])
    with patch.object(QDesktopServices, "openUrl") as opened:
        window.dashboard.cards[0].open_folder_button.click()
    assert opened.call_args.args[0].toLocalFile() == str(tmp_path)


def test_a_missing_folder_is_reported(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    gone = replace(
        google_account,
        sync_target=replace(google_account.sync_target, local_path=tmp_path / "gone"),
    )
    window = window_with(qtbot, [profile(gone)])
    with (
        patch.object(QDesktopServices, "openUrl") as opened,
        patch.object(QMessageBox, "warning") as warned,
    ):
        window.dashboard.cards[0].open_folder_button.click()
    opened.assert_not_called()
    assert "does not exist" in warned.call_args.args[2]


def test_every_saved_change_is_reported(
    google_account: CloudAccount, tmp_path: Path
) -> None:
    changes: list[bool] = []
    repository = ObservedAccountRepository(
        TomlAccountRepository(tmp_path / "accounts.toml"), lambda: changes.append(True)
    )
    owner = profile(google_account)
    repository.save(owner)
    assert repository.get(owner.id) == owner
    assert repository.list_all() == [owner]
    repository.remove(owner.id)
    assert changes == [True, True]
