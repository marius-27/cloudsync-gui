"""Listing conflicts and choosing what to keep (FR-08)."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtWidgets import QLabel
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    ConflictChoice,
    SyncConflict,
)
from cloudsync_gui.infrastructure.file_reading import read_content
from cloudsync_gui.presentation.dialogs import (
    CompareDialog,
    ConflictsDialog,
    OpenConflict,
)
from cloudsync_gui.presentation.views import MainWindow

FOUND = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
BOTH = ConflictChoice.KEEP_BOTH


def profile(account: CloudAccount) -> AccountProfile:
    return AccountProfile(account=account, created_at=FOUND)


def conflict(account: CloudAccount, path: str, local: str | None) -> SyncConflict:
    return SyncConflict(
        account_id=account.id,
        path=PurePosixPath(path),
        detected_at=FOUND,
        local_copy=None if local is None else PurePosixPath(local),
    )


def test_open_conflicts_and_their_choices(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    first = conflict(google_account, "plan.txt", "plan.txt.conflict1")
    second = conflict(google_account, "notes.txt", None)
    dialog = ConflictsDialog(
        [OpenConflict(owner, first, (BOTH,)), OpenConflict(owner, second, ())], []
    )
    qtbot.addWidget(dialog)
    assert dialog.tabs.tabText(0) == "Open (2)"
    row = dialog.open_list.topLevelItem(0)
    assert row is not None
    assert [row.text(i) for i in range(4)] == [
        google_account.display_name,
        "plan.txt",
        "plan.txt.conflict1",
        "not known",
    ]
    assert dialog.keep_both_button.isEnabled()
    assert not dialog.keep_local_button.isEnabled()
    assert not dialog.keep_online_button.isEnabled()

    with qtbot.waitSignal(dialog.resolve_requested) as blocker:
        dialog.keep_both_button.click()
    assert blocker.args == [owner, first, BOTH]

    second_row = dialog.open_list.topLevelItem(1)
    assert second_row is not None
    dialog.open_list.setCurrentItem(second_row)
    assert not dialog.keep_both_button.isEnabled()


def test_after_a_decision_the_lists_change(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    open_one = conflict(google_account, "plan.txt", "plan.txt.conflict1")
    dialog = ConflictsDialog([OpenConflict(owner, open_one, (BOTH,))], [])
    qtbot.addWidget(dialog)
    done = open_one.resolved(BOTH, datetime(2026, 12, 1, 10, 0, tzinfo=UTC))
    dialog.show_conflicts([], [(owner, done)])
    assert dialog.tabs.tabText(0) == "Open (0)"
    assert not dialog.keep_both_button.isEnabled()
    row = dialog.history_list.topLevelItem(0)
    assert row is not None
    assert [row.text(i) for i in range(3)] == [
        google_account.display_name,
        "plan.txt",
        "Kept both",
    ]


def test_the_window_shows_how_many_wait(qtbot: QtBot) -> None:
    window = MainWindow(list_accounts=lambda: [])
    qtbot.addWidget(window)
    window.show_open_conflicts(3)
    assert window.conflicts_action.text() == "Co&nflicts (3)…"
    assert "3 file(s) were changed on both sides" in window.statusBar().currentMessage()
    window.show_open_conflicts(0)
    assert window.conflicts_action.text() == "Co&nflicts…"
    with qtbot.waitSignal(window.conflicts_requested):
        window.conflicts_action.trigger()


def test_the_backup_folder_is_named_and_every_choice_offered(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    open_one = conflict(google_account, "plan.txt", "plan.txt.conflict1")
    choices = tuple(ConflictChoice)
    dialog = ConflictsDialog(
        [OpenConflict(owner, open_one, choices)],
        [],
        backup_folder=Path("/home/u/.local/share/cloudsync-gui/backups"),
    )
    qtbot.addWidget(dialog)
    explanation = dialog.findChildren(QLabel)[0].text()
    assert "(/home/u/.local/share/cloudsync-gui/backups)" in explanation
    with qtbot.waitSignal(dialog.resolve_requested) as blocker:
        dialog.keep_online_button.click()
    assert blocker.args == [owner, open_one, ConflictChoice.KEEP_ONLINE]
    with qtbot.waitSignal(dialog.resolve_requested) as blocker:
        dialog.keep_local_button.click()
    assert blocker.args == [owner, open_one, ConflictChoice.KEEP_LOCAL]


@pytest.fixture
def shown(monkeypatch: pytest.MonkeyPatch) -> list[CompareDialog]:
    """The compare windows opened, recorded instead of shown."""
    windows: list[CompareDialog] = []

    def exec_(viewer: CompareDialog) -> int:
        windows.append(viewer)
        return 0

    monkeypatch.setattr(CompareDialog, "exec", exec_)
    return windows


def in_folder(account: CloudAccount, folder: Path) -> CloudAccount:
    return replace(account, sync_target=replace(account.sync_target, local_path=folder))


def test_compare_both_versions(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    shown: list[CompareDialog],
) -> None:
    account = in_folder(google_account, tmp_path)
    (tmp_path / "plan.txt.conflict1").write_text("mine\n", encoding="utf-8")
    (tmp_path / "plan.txt.conflict2").write_text("theirs\n", encoding="utf-8")
    both = replace(
        conflict(account, "plan.txt", "plan.txt.conflict1"),
        online_copy=PurePosixPath("plan.txt.conflict2"),
    )
    dialog = ConflictsDialog(
        [OpenConflict(profile(account), both, (BOTH,))], [], read_content=read_content
    )
    qtbot.addWidget(dialog)
    assert dialog.compare_button.isEnabled()

    dialog.compare_button.click()

    (viewer,) = shown
    header = viewer.diff_list.headerItem()
    assert [header.text(1), header.text(4)] == [
        "This computer's version",
        "Online version",
    ]
    assert viewer.summary.text() == "1 difference(s)."


def test_one_known_version_is_shown_alone(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    shown: list[CompareDialog],
) -> None:
    account = in_folder(google_account, tmp_path)
    (tmp_path / "plan.txt.conflict1").write_text("mine\n", encoding="utf-8")
    only_local = conflict(account, "plan.txt", "plan.txt.conflict1")
    dialog = ConflictsDialog(
        [OpenConflict(profile(account), only_local, (BOTH,))],
        [],
        read_content=read_content,
    )
    qtbot.addWidget(dialog)
    item = dialog.open_list.topLevelItem(0)
    assert item is not None
    dialog.open_list.itemDoubleClicked.emit(item, 0)
    (viewer,) = shown
    assert viewer.text_view.toPlainText() == "mine\n"


def test_unknown_versions_cannot_be_compared(
    qtbot: QtBot, google_account: CloudAccount, shown: list[CompareDialog]
) -> None:
    unknown = conflict(google_account, "plan.txt", None)
    dialog = ConflictsDialog(
        [OpenConflict(profile(google_account), unknown, ())],
        [],
        read_content=read_content,
    )
    qtbot.addWidget(dialog)
    assert not dialog.compare_button.isEnabled()
    assert dialog.compare_button.toolTip() == "Where the versions are is not known."
    dialog.compare_selected()
    assert shown == []


def test_without_a_way_to_read_there_is_no_compare(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    owner = profile(google_account)
    dialog = ConflictsDialog(
        [OpenConflict(owner, conflict(google_account, "a", "a.conflict1"), ())], []
    )
    qtbot.addWidget(dialog)
    assert dialog.compare_button.isHidden()
