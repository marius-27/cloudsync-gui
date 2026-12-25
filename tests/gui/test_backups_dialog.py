"""Seeing the files kept aside, account by account (D37)."""

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtWidgets import QLabel, QMenu, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    KeptBackup,
    SyncDirection,
)
from cloudsync_gui.presentation.dialogs import BackupsDialog
from cloudsync_gui.presentation.labels import data_size
from cloudsync_gui.presentation.views import MainWindow

CREATED = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
TAKEN = datetime(2026, 12, 2, 9, 0).astimezone()
CHANGED = datetime(2026, 12, 1, 18, 30, 15).astimezone()
SIZE = data_size(2048)


def profile(account: CloudAccount) -> AccountProfile:
    return AccountProfile(account=account, created_at=CREATED)


def kept(
    account: CloudAccount,
    run_folder: Path,
    path: str,
    *,
    taken_at: datetime | None = TAKEN,
) -> KeptBackup:
    return KeptBackup(
        account_id=account.id,
        run_folder=run_folder,
        path=PurePosixPath(path),
        taken_at=taken_at,
        size=2048,
        modified_at=CHANGED,
    )


def rows(dialog: BackupsDialog) -> list[list[str]]:
    tree = dialog.backup_list
    return [
        [item.text(column) for column in range(tree.columnCount())]
        for item in (tree.topLevelItem(i) for i in range(tree.topLevelItemCount()))
        if item is not None
    ]


def test_each_accounts_backups_are_listed(
    qtbot: QtBot,
    google_account: CloudAccount,
    onedrive_account: CloudAccount,
    tmp_path: Path,
) -> None:
    google, onedrive = profile(google_account), profile(onedrive_account)
    run = tmp_path / "2026-12-02_09-00-00"
    backups = {
        google.id: [
            kept(google_account, run, "docs/plan.txt"),
            kept(google_account, tmp_path / "by hand", "notes.md", taken_at=None),
        ],
        onedrive.id: [],
    }
    asked: list[AccountProfile] = []

    def list_backups(owner: AccountProfile) -> list[KeptBackup]:
        asked.append(owner)
        return backups[owner.id]

    dialog = BackupsDialog([google, onedrive], list_backups)
    qtbot.addWidget(dialog)

    assert asked == [google]
    assert rows(dialog) == [
        ["docs/plan.txt", "2026-12-02 09:00:00", SIZE, "2026-12-01 18:30:15"],
        ["notes.md", "not known", SIZE, "2026-12-01 18:30:15"],
    ]
    first = dialog.backup_list.topLevelItem(0)
    assert first is not None
    assert first.toolTip(0) == str(run / "docs" / "plan.txt")
    assert dialog.selected() == backups[google.id][0]
    assert dialog.message.text() == "2 file(s) kept."
    assert dialog.open_folder_button.isEnabled()

    dialog.account_choice.setCurrentIndex(1)
    assert asked == [google, onedrive]
    assert rows(dialog) == []
    assert dialog.message.text() == "No files were kept for this account."
    assert not dialog.open_folder_button.isEnabled()


def test_refresh_reads_the_backups_again(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    found: list[KeptBackup] = []
    dialog = BackupsDialog([profile(google_account)], lambda _: list(found))
    qtbot.addWidget(dialog)
    assert rows(dialog) == []
    found.append(kept(google_account, tmp_path, "plan.txt"))
    dialog.refresh_button.click()
    assert [row[0] for row in rows(dialog)] == ["plan.txt"]


def test_a_folder_that_cannot_be_read_is_explained(
    qtbot: QtBot, google_account: CloudAccount
) -> None:
    def unreadable(_: AccountProfile) -> list[KeptBackup]:
        raise PermissionError(13, "Permission denied")

    dialog = BackupsDialog([profile(google_account)], unreadable)
    qtbot.addWidget(dialog)
    assert rows(dialog) == []
    assert dialog.message.text() == "The backups could not be read: Permission denied"
    assert not dialog.open_folder_button.isEnabled()


def test_without_accounts(qtbot: QtBot) -> None:
    dialog = BackupsDialog([], lambda _: [])
    qtbot.addWidget(dialog)
    assert dialog.current_account() is None
    assert dialog.message.text() == "There are no accounts."
    assert not dialog.open_folder_button.isEnabled()


def test_the_backup_folder_is_named(qtbot: QtBot, google_account: CloudAccount) -> None:
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [],
        backup_root=Path("/home/u/.local/share/cloudsync-gui/backups"),
    )
    qtbot.addWidget(dialog)
    explanation = dialog.findChildren(QLabel)[0].text()
    assert "(/home/u/.local/share/cloudsync-gui/backups)" in explanation


def test_open_folder_shows_the_folder_holding_the_file(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    (tmp_path / "docs").mkdir()
    opened: list[Path] = []

    def open_folder(folder: Path) -> bool:
        opened.append(folder)
        return True

    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "docs/plan.txt")],
        open_folder=open_folder,
    )
    qtbot.addWidget(dialog)
    dialog.open_folder_button.click()
    assert opened == [tmp_path / "docs"]


@pytest.mark.parametrize(
    ("exists", "opens", "message"),
    [
        (False, True, "no longer exists"),
        (True, False, "The file manager could not be opened"),
    ],
)
def test_open_folder_problems_are_explained(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    exists: bool,
    opens: bool,
    message: str,
) -> None:
    if exists:
        (tmp_path / "docs").mkdir()
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox,
        "warning",
        lambda _parent, _title, text, *_: warnings.append(text),
    )
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "docs/plan.txt")],
        open_folder=lambda _: opens,
    )
    qtbot.addWidget(dialog)
    dialog.open_selected_folder()
    assert len(warnings) == 1
    assert message in warnings[0]
    assert str(tmp_path / "docs") in warnings[0]


def test_the_window_offers_the_backups(qtbot: QtBot) -> None:
    window = MainWindow(list_accounts=lambda: [])
    qtbot.addWidget(window)
    file_menu = window.menuBar().findChildren(QMenu)[0]
    assert window.backups_action in file_menu.actions()
    assert window.backups_action.text() == "&Backups…"
    with qtbot.waitSignal(window.backups_requested):
        window.backups_action.trigger()


class Answers:
    """Records the message boxes shown, and answers the questions."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, answer: QMessageBox.StandardButton
    ) -> None:
        self.questions: list[str] = []
        self.warnings: list[str] = []
        self.notes: list[str] = []

        def question(_parent: object, _title: str, text: str, *_: object) -> object:
            self.questions.append(text)
            return answer

        monkeypatch.setattr(QMessageBox, "question", question)
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, _title, text, *_: self.warnings.append(text),
        )
        monkeypatch.setattr(
            QMessageBox,
            "information",
            lambda _parent, _title, text, *_: self.notes.append(text),
        )


YES = QMessageBox.StandardButton.Yes
NO = QMessageBox.StandardButton.No


def test_restore_after_confirming(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = profile(google_account)
    found = [kept(google_account, tmp_path, "docs/plan.txt")]
    restored: list[tuple[AccountProfile, KeptBackup]] = []

    def restore(who: AccountProfile, backup: KeptBackup) -> KeptBackup | None:
        restored.append((who, backup))
        found.clear()
        return None

    answers = Answers(monkeypatch, YES)
    dialog = BackupsDialog([owner], lambda _: list(found), restore=restore)
    qtbot.addWidget(dialog)
    assert dialog.restore_button.isEnabled()
    first = found[0]

    dialog.restore_button.click()

    assert restored == [(owner, first)]
    (question,) = answers.questions
    assert str(Path("/home/user/OneDrive/docs/plan.txt")) in question
    assert "kept as a new backup first" in question
    assert "sends it online" in question
    assert rows(dialog) == []
    assert dialog.message.text() == "docs/plan.txt was restored."


def test_restore_says_when_the_replaced_file_was_kept(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    backup = kept(google_account, tmp_path, "plan.txt")
    Answers(monkeypatch, YES)
    dialog = BackupsDialog(
        [profile(google_account)], lambda _: [backup], restore=lambda _w, b: b
    )
    qtbot.addWidget(dialog)
    dialog.restore_selected()
    assert dialog.message.text() == (
        "plan.txt was restored. The file that was there is now the newest backup."
    )


def test_a_download_only_account_is_warned(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    account = replace(
        google_account,
        sync_target=replace(
            google_account.sync_target, direction=SyncDirection.DOWNLOAD_ONLY
        ),
    )
    answers = Answers(monkeypatch, NO)
    restored: list[KeptBackup] = []
    dialog = BackupsDialog(
        [profile(account)],
        lambda _: [kept(account, tmp_path, "plan.txt")],
        restore=lambda _w, b: restored.append(b),
    )
    qtbot.addWidget(dialog)
    dialog.restore_selected()
    (question,) = answers.questions
    assert "replaces it again with the online version" in question
    assert restored == []


def test_a_failed_restore_is_explained(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(_w: AccountProfile, _b: KeptBackup) -> KeptBackup | None:
        raise OSError("/home/user/OneDrive/plan.txt is not a regular file")

    answers = Answers(monkeypatch, YES)
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "plan.txt")],
        restore=fail,
    )
    qtbot.addWidget(dialog)
    dialog.restore_selected()
    assert answers.warnings == [
        "plan.txt was not restored: /home/user/OneDrive/plan.txt is not a regular file"
    ]
    assert [row[0] for row in rows(dialog)] == ["plan.txt"]


def test_a_synchronizing_account_cannot_restore(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    running = [True]
    answers = Answers(monkeypatch, YES)
    restored: list[KeptBackup] = []
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "plan.txt")],
        restore=lambda _w, b: restored.append(b),
        is_running=lambda _: running[0],
    )
    qtbot.addWidget(dialog)
    assert not dialog.restore_button.isEnabled()
    assert "is synchronizing" in dialog.restore_button.toolTip()
    dialog.restore_selected()
    assert answers.questions == []
    assert len(answers.notes) == 1
    assert restored == []

    running[0] = False
    dialog.refresh()
    assert dialog.restore_button.isEnabled()
    assert dialog.restore_button.toolTip() == ""


def test_without_a_way_to_restore_there_is_no_button(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    dialog = BackupsDialog(
        [profile(google_account)], lambda _: [kept(google_account, tmp_path, "a")]
    )
    qtbot.addWidget(dialog)
    assert dialog.restore_button.isHidden()
