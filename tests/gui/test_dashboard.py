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
    AccountStorage,
    CloudAccount,
    LocalUsage,
    SyncState,
    SyncStatus,
    TransferProgress,
)
from cloudsync_gui.infrastructure.persistence import TomlAccountRepository
from cloudsync_gui.presentation.views import MainWindow
from cloudsync_gui.presentation.views.dashboard import DashboardPage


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


def test_global_controls_respect_active_and_scheduled_accounts(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    first, second = profile(onedrive_account), profile(google_account)
    statuses = {
        first.id: SyncStatus(account_id=first.id, state=SyncState.SYNCING),
        second.id: SyncStatus(account_id=second.id, state=SyncState.STOPPED),
    }
    # The second account is scheduled even though no process is running.
    stoppable = [first, second]
    window = MainWindow(
        list_accounts=lambda: [first, second],
        status_of=lambda p: statuses[p.id],
        stoppable_accounts=lambda: list(stoppable),
    )
    qtbot.addWidget(window)
    started: list[AccountProfile] = []
    synced: list[AccountProfile] = []
    stopped: list[AccountProfile] = []
    window.start_sync_requested.connect(started.append)
    window.sync_now_requested.connect(synced.append)
    window.stop_sync_requested.connect(stopped.append)

    assert not window.dashboard.start_all_button.isEnabled()
    window.dashboard.sync_all_button.click()
    window.dashboard.stop_all_button.click()
    assert started == []
    assert synced == [second]
    assert stopped == [first, second]


def test_global_controls_follow_account_and_status_changes(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    profiles: list[AccountProfile] = []
    status = SyncStatus(account_id=owner.id)
    window = MainWindow(
        list_accounts=lambda: list(profiles), status_of=lambda _: status
    )
    qtbot.addWidget(window)
    assert not window.dashboard.start_all_button.isEnabled()
    profiles.append(owner)
    window.refresh_dashboard()
    assert window.dashboard.start_all_button.isEnabled()
    started: list[AccountProfile] = []
    window.start_sync_requested.connect(started.append)
    window.dashboard.start_all_button.click()
    assert started == [owner]
    status = SyncStatus(account_id=owner.id, state=SyncState.SYNCING)
    window.show_status(status)
    qtbot.waitUntil(lambda: not window.dashboard.sync_all_button.isEnabled())
    profiles.clear()
    window.refresh_dashboard()
    assert not window.dashboard.start_all_button.isEnabled()


def test_global_start_rechecks_state_between_accounts_and_skips_attention(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    first, second = profile(onedrive_account), profile(google_account)
    statuses = {
        first.id: SyncStatus(account_id=first.id),
        second.id: SyncStatus(account_id=second.id),
    }
    window = MainWindow(
        list_accounts=lambda: [first, second], status_of=lambda p: statuses[p.id]
    )
    qtbot.addWidget(window)
    started: list[AccountProfile] = []

    def on_start(owner: AccountProfile) -> None:
        started.append(owner)
        statuses[second.id] = SyncStatus(
            account_id=second.id,
            state=SyncState.ERROR,
            error_message="Sign in required",
            sign_in_required=True,
        )

    window.start_sync_requested.connect(on_start)
    window.dashboard.start_all_button.click()
    assert started == [first]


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
    with (
        patch.object(QDesktopServices, "openUrl", return_value=True) as opened,
        patch.object(QMessageBox, "warning") as warned,
    ):
        window.dashboard.cards[0].open_folder_button.click()
    assert opened.call_args.args[0].toLocalFile() == str(tmp_path)
    warned.assert_not_called()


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


def test_file_manager_refusal_is_reported(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    folder = tmp_path / "Documente #1 %"
    folder.mkdir()
    account = replace(
        google_account,
        sync_target=replace(google_account.sync_target, local_path=folder),
    )
    window = window_with(qtbot, [profile(account)])
    with (
        patch.object(QDesktopServices, "openUrl", return_value=False) as opened,
        patch.object(QMessageBox, "warning") as warned,
    ):
        window.dashboard.cards[0].open_folder_button.click()
    assert opened.call_args.args[0].toLocalFile() == str(folder)
    assert "could not be opened" in warned.call_args.args[2]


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


def test_progress_and_space_reach_only_their_accounts_card(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    window = window_with(qtbot, [profile(onedrive_account), profile(google_account)])
    window.show()
    onedrive, google = window.dashboard.cards

    window.show_progress(
        google_account.id, TransferProgress(files_done=1, files_total=4)
    )
    assert google.progress_bar.isVisible()
    assert google.progress_bar.value() == 25
    assert not onedrive.progress_bar.isVisible()

    usage = LocalUsage(used=2048, files=3, free=10**9, total=10**10)
    window.show_storage(onedrive_account.id, AccountStorage(local=usage))
    assert "3 file(s)" in onedrive.local_storage_label.text()
    assert onedrive.local_storage_label.isVisible()
    assert not google.local_storage_label.isVisible()

    window.show_progress(google_account.id, None)  # the transfer ended
    assert not google.progress_bar.isVisible()


def test_space_figures_survive_a_change_of_accounts(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    """Cards are rebuilt when an account is added; the space already
    measured is not lost until the next measurement."""
    profiles = [profile(onedrive_account)]
    window = window_with(qtbot, profiles)
    usage = LocalUsage(used=2048, files=3, free=10**9, total=10**10)
    window.show_storage(onedrive_account.id, AccountStorage(local=usage))

    profiles.append(profile(google_account))
    window.refresh_dashboard()

    rebuilt = window.dashboard.cards[0]
    assert rebuilt.account == onedrive_account
    assert "3 file(s)" in rebuilt.local_storage_label.text()


def test_runs_recorded_before_a_restart_reach_their_cards_and_survive_a_rebuild(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    profiles = [profile(onedrive_account)]
    window = window_with(qtbot, profiles)
    earlier = datetime(2026, 12, 4, 18, 5, tzinfo=UTC)
    shown = earlier.astimezone().strftime("%Y-%m-%d %H:%M")

    window.show_earlier_syncs({onedrive_account.id: earlier})
    assert window.dashboard.cards[0].last_sync_label.text() == f"Last sync: {shown}"

    profiles.append(profile(google_account))
    window.refresh_dashboard()
    onedrive, google = window.dashboard.cards
    assert onedrive.last_sync_label.text() == f"Last sync: {shown}"
    assert google.last_sync_label.text() == "Last sync: never"


def test_cards_of_scheduled_accounts_can_be_stopped(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    scheduled = [owner]
    window = MainWindow(
        list_accounts=lambda: [owner],
        status_of=lambda p: SyncStatus(account_id=p.id),  # between two runs
        stoppable_accounts=lambda: list(scheduled),
    )
    qtbot.addWidget(window)
    card = window.dashboard.cards[0]
    assert card.toggle_button.text() == "Stop"
    window.stop_sync_requested.connect(lambda _profile: scheduled.clear())
    with qtbot.waitSignal(window.stop_sync_requested) as stopped:
        card.toggle_button.click()
    assert stopped.args == [owner]
    # No engine status follows: the card looks again by itself.
    qtbot.waitUntil(lambda: card.toggle_button.text() == "Start")
    window.start_sync_requested.connect(lambda p: scheduled.append(p))
    card.toggle_button.click()
    qtbot.waitUntil(lambda: card.toggle_button.text() == "Stop")


def test_rebuilt_cards_keep_knowing_they_are_scheduled(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    dashboard = DashboardPage()
    qtbot.addWidget(dashboard)
    owner = profile(google_account)
    dashboard.show_scheduled(frozenset({owner.id}))
    dashboard.show_accounts([owner], lambda p: SyncStatus(account_id=p.id))
    assert dashboard.cards[0].toggle_button.text() == "Stop"
