"""Showing what a compatibility check found (D31), and asking for one."""

from datetime import UTC, datetime
from pathlib import PurePosixPath
from unittest.mock import patch

from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    CompatibilityFailure,
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
)
from cloudsync_gui.presentation.dialogs import CompatibilityDialog, SelectAccountDialog
from cloudsync_gui.presentation.labels import MAX_COMPATIBILITY_EXAMPLES
from cloudsync_gui.presentation.views import MainWindow


def profile(account: CloudAccount) -> AccountProfile:
    return AccountProfile(account=account, created_at=datetime(2026, 12, 1, tzinfo=UTC))


def issue(
    problem: CompatibilityProblem, path: str, detail: str = ""
) -> CompatibilityIssue:
    return CompatibilityIssue(problem, PurePosixPath(path), detail)


def open_dialog(qtbot: QtBot, account: CloudAccount) -> CompatibilityDialog:
    dialog = CompatibilityDialog(profile(account))
    qtbot.addWidget(dialog)
    return dialog


def test_checking_then_the_findings(
    qtbot: QtBot, onedrive_account: CloudAccount
) -> None:
    dialog = open_dialog(qtbot, onedrive_account)
    assert "Checking the items" in dialog.result_label.text()
    dialog.show_result(
        CompatibilityReport(
            (
                issue(CompatibilityProblem.INVALID_NAME, "a<b>.txt", "contains <"),
                issue(CompatibilityProblem.PATH_TOO_LONG, "deep/x", "401 characters"),
                issue(CompatibilityProblem.CASE_CONFLICT, "Plan.txt", "also plan.txt"),
            ),
            10,
        )
    )
    text = dialog.result_label.text()
    assert "1 name(s) are not accepted by OneDrive" in text
    assert "<code>a&lt;b&gt;.txt</code> (contains &lt;)" in text
    assert "1 path(s) are too long for OneDrive" in text
    assert "only one of each is uploaded" in text


def test_a_clean_report(qtbot: QtBot, google_account: CloudAccount) -> None:
    dialog = open_dialog(qtbot, google_account)
    dialog.show_result(CompatibilityReport((), 12))
    assert "No problems found among 12 checked item(s)." in dialog.result_label.text()


def test_long_lists_are_shortened(qtbot: QtBot, google_account: CloudAccount) -> None:
    dialog = open_dialog(qtbot, google_account)
    extra = 5
    issues = tuple(
        issue(CompatibilityProblem.DUPLICATE_NAME, f"dup-{n:03}.txt", "2 items")
        for n in range(MAX_COMPATIBILITY_EXAMPLES + extra)
    )
    dialog.show_result(CompatibilityReport(issues, 100))
    text = dialog.result_label.text()
    assert f"{len(issues)} name(s) are used by several items" in text
    assert text.count("dup-") == MAX_COMPATIBILITY_EXAMPLES
    assert f"and {extra} more" in text


def test_a_failure_says_nothing_is_known(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    dialog = open_dialog(qtbot, google_account)
    dialog.show_result(CompatibilityFailure("signed out"))
    assert "could not be checked: signed out" in dialog.result_label.text()


def test_what_each_service_cannot_check_is_said(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    assert "OneNote" in open_dialog(qtbot, onedrive_account).scope_label.text()
    assert (
        "Google Drive folders" in open_dialog(qtbot, google_account).scope_label.text()
    )


def test_closing_stops_the_check(qtbot: QtBot, google_account: CloudAccount) -> None:
    dialog = open_dialog(qtbot, google_account)
    stopped: list[bool] = []
    dialog.check_started(lambda: stopped.append(True))
    dialog.reject()
    assert stopped == [True]


def test_a_finished_check_is_not_stopped(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    dialog = open_dialog(qtbot, google_account)
    stopped: list[bool] = []
    dialog.check_started(lambda: stopped.append(True))
    dialog.show_result(CompatibilityReport((), 0))
    dialog.reject()
    assert stopped == []


def test_the_menu_asks_which_account(
    qtbot: QtBot, onedrive_account: CloudAccount, google_account: CloudAccount
) -> None:
    profiles = [profile(onedrive_account), profile(google_account)]
    window = MainWindow(list_accounts=lambda: profiles)
    qtbot.addWidget(window)

    def choose_second(self: SelectAccountDialog) -> int:
        self.account_combo.setCurrentIndex(1)
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(SelectAccountDialog, "exec", choose_second),
        qtbot.waitSignal(window.compatibility_check_requested) as blocker,
    ):
        window.compatibility_action.trigger()
    assert blocker.args == [profiles[1]]
