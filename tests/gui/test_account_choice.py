"""Every File menu action that works on one account, with several or none.

With several accounts the user first picks one; cancelling that choice
changes nothing and opens nothing else, and the account picked is the one
changed. Without accounts the user is told so and no dialog opens.
"""

from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QDialog, QInputDialog, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import AccountProfile, ConflictPolicy
from cloudsync_gui.presentation.dialogs import (
    DeletionLimitDialog,
    DirectionDialog,
    IntervalDialog,
)
from cloudsync_gui.presentation.dialogs.select_account_dialog import (
    SelectAccountDialog,
)
from cloudsync_gui.presentation.views import MainWindow
from tests.gui.test_remove_account_dialog import PROFILES, can_revoke

ONEDRIVE, GOOGLE = PROFILES

# Actions that change one account's settings, by their attribute's name.
SETTINGS_ACTIONS = [
    "direction_action",
    "interval_action",
    "deletion_limit_action",
    "folders_action",
    "google_export_action",
    "conflict_policy_action",
]
# Every action that works on one account.
ACCOUNT_ACTIONS = [
    "start_sync_action",
    "sync_now_action",
    *SETTINGS_ACTIONS,
    "compatibility_action",
]


def make_window(
    qtbot: QtBot,
    profiles: list[AccountProfile],
    running: list[AccountProfile] | None = None,
) -> MainWindow:
    window = MainWindow(
        list_accounts=lambda: profiles,
        can_revoke=can_revoke,
        stoppable_accounts=lambda: running or [],
        browse_folders=lambda _: lambda *_: lambda: None,
    )
    qtbot.addWidget(window)
    return window


def never(*_: object, **__: object) -> Any:
    raise AssertionError("This dialog must not open")


def pick(index: int | None) -> Callable[[SelectAccountDialog], int]:
    """The user's answer to the account chooser (None: Cancel)."""

    def answer(self: SelectAccountDialog) -> int:
        if index is None:
            return QDialog.DialogCode.Rejected.value
        self.account_combo.setCurrentIndex(index)
        return QDialog.DialogCode.Accepted.value

    return answer


@pytest.fixture
def no_other_dialog() -> Iterator[None]:
    """Fail if any dialog that follows the choice of account opens."""
    with (
        patch.object(DirectionDialog, "exec", never),
        patch.object(IntervalDialog, "exec", never),
        patch.object(DeletionLimitDialog, "exec", never),
        patch.object(QInputDialog, "getItem", never),
        patch(
            "cloudsync_gui.presentation.views.main_window.FolderSelectionDialog",
            never,
        ),
    ):
        yield


@pytest.fixture(autouse=True)
def no_unexpected_message() -> Iterator[None]:
    """A message box nobody expects would wait for a click forever; fail
    instead. Tests that expect one patch it again inside."""
    with (
        patch.object(QMessageBox, "information", never),
        patch.object(QMessageBox, "warning", never),
        patch.object(QMessageBox, "question", never),
    ):
        yield


def emitted(window: MainWindow) -> list[tuple[object, ...]]:
    """Every request the window sends, recorded in order."""
    seen: list[tuple[object, ...]] = []
    for name in (
        "start_sync_requested",
        "stop_sync_requested",
        "sync_now_requested",
        "direction_change_requested",
        "interval_change_requested",
        "deletion_limit_change_requested",
        "selection_change_requested",
        "google_export_change_requested",
        "conflict_policy_change_requested",
        "compatibility_check_requested",
    ):
        getattr(window, name).connect(
            lambda *args, name=name: seen.append((name, *args))
        )
    return seen


@pytest.mark.parametrize("action", ACCOUNT_ACTIONS)
def test_without_accounts_the_user_is_told_and_nothing_opens(
    qtbot: QtBot, action: str, no_other_dialog: None
) -> None:
    window = make_window(qtbot, [])
    requests = emitted(window)
    with (
        patch.object(SelectAccountDialog, "exec", never),
        patch.object(QMessageBox, "information") as told,
    ):
        getattr(window, action).trigger()
    assert told.call_count == 1
    assert requests == []


@pytest.mark.parametrize("action", ACCOUNT_ACTIONS)
def test_cancelling_the_choice_of_account_changes_nothing(
    qtbot: QtBot, action: str, no_other_dialog: None
) -> None:
    window = make_window(qtbot, PROFILES)
    requests = emitted(window)
    with (
        patch.object(SelectAccountDialog, "exec", pick(None)),
        patch.object(QMessageBox, "information", never),
    ):
        getattr(window, action).trigger()
    assert requests == []


def test_the_account_picked_is_the_one_started(qtbot: QtBot) -> None:
    window = make_window(qtbot, PROFILES)
    requests = emitted(window)
    for action in ("start_sync_action", "sync_now_action", "compatibility_action"):
        with patch.object(SelectAccountDialog, "exec", pick(1)):
            getattr(window, action).trigger()
    assert [request[1] for request in requests] == [GOOGLE, GOOGLE, GOOGLE]


def test_the_account_picked_is_the_one_whose_interval_changes(
    qtbot: QtBot,
) -> None:
    window = make_window(qtbot, PROFILES)

    def ten_minutes(self: IntervalDialog) -> int:
        self.minutes.setValue(10)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(SelectAccountDialog, "exec", pick(1)),
        patch.object(IntervalDialog, "exec", ten_minutes),
        qtbot.waitSignal(window.interval_change_requested) as blocker,
    ):
        window.interval_action.trigger()
    assert blocker.args == [GOOGLE, 600]


def test_the_account_picked_is_the_one_whose_deletion_limit_changes(
    qtbot: QtBot,
) -> None:
    window = make_window(qtbot, PROFILES)
    limit = ONEDRIVE.account.deletion_limit + 1

    def raise_limit(self: DeletionLimitDialog) -> int:
        self.limit.setValue(limit)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(SelectAccountDialog, "exec", pick(0)),
        patch.object(DeletionLimitDialog, "exec", raise_limit),
        qtbot.waitSignal(window.deletion_limit_change_requested) as blocker,
    ):
        window.deletion_limit_action.trigger()
    assert blocker.args == [ONEDRIVE, limit]


def test_the_account_picked_is_the_one_whose_direction_changes(
    qtbot: QtBot,
) -> None:
    window = make_window(qtbot, PROFILES)
    shown: list[AccountProfile] = []

    def accept(self: DirectionDialog) -> int:
        shown.append(self._profile)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(SelectAccountDialog, "exec", pick(1)),
        patch.object(DirectionDialog, "exec", accept),
        qtbot.waitSignal(window.direction_change_requested) as blocker,
    ):
        window.direction_action.trigger()
    assert shown == [GOOGLE]
    assert blocker.args[0] is GOOGLE


def test_the_account_picked_is_the_one_whose_conflict_policy_changes(
    qtbot: QtBot,
) -> None:
    window = make_window(qtbot, PROFILES)

    def last_choice(*args: object) -> tuple[str, bool]:
        labels = args[3]
        assert isinstance(labels, list)
        return labels[-1], True  # the online version wins

    with (
        patch.object(SelectAccountDialog, "exec", pick(1)),
        patch.object(QInputDialog, "getItem", last_choice),
        qtbot.waitSignal(window.conflict_policy_change_requested) as blocker,
    ):
        window.conflict_policy_action.trigger()
    assert blocker.args == [GOOGLE, ConflictPolicy.ONLINE]


def test_choosing_the_policy_already_set_changes_nothing(qtbot: QtBot) -> None:
    window = make_window(qtbot, [GOOGLE])

    def current_choice(*args: object) -> tuple[str, bool]:
        labels, current = args[3], args[4]
        assert isinstance(labels, list) and isinstance(current, int)
        return labels[current], True

    with (
        patch.object(QInputDialog, "getItem", current_choice),
        qtbot.assertNotEmitted(window.conflict_policy_change_requested),
    ):
        window.conflict_policy_action.trigger()


def test_choosing_the_export_format_already_set_changes_nothing(
    qtbot: QtBot,
) -> None:
    window = make_window(qtbot, [GOOGLE])

    def current_choice(*args: object) -> tuple[str, bool]:
        labels, current = args[3], args[4]
        assert isinstance(labels, list) and isinstance(current, int)
        return labels[current], True

    with (
        patch.object(QInputDialog, "getItem", current_choice),
        patch.object(QMessageBox, "warning", never),  # no needless warning
        qtbot.assertNotEmitted(window.google_export_change_requested),
    ):
        window.google_export_action.trigger()


def test_export_formats_are_only_for_google_drive(
    qtbot: QtBot, no_other_dialog: None
) -> None:
    window = make_window(qtbot, PROFILES)
    with (
        patch.object(SelectAccountDialog, "exec", pick(0)),  # OneDrive
        patch.object(QMessageBox, "information") as told,
        qtbot.assertNotEmitted(window.google_export_change_requested),
    ):
        window.google_export_action.trigger()
    assert "Google Drive" in told.call_args.args[2]


def test_cancelling_which_run_to_stop_stops_nothing(qtbot: QtBot) -> None:
    """The other stop cases are in test_stop_and_quit."""
    window = make_window(qtbot, PROFILES, running=PROFILES)
    with (
        patch.object(SelectAccountDialog, "exec", pick(None)),
        qtbot.assertNotEmitted(window.stop_sync_requested),
    ):
        window.stop_sync_action.trigger()
