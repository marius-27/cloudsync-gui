"""Seeing the files kept aside, account by account (D37)."""

from collections.abc import Callable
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
    ProviderType,
    SyncDirection,
)
from cloudsync_gui.infrastructure.file_reading import read_content
from cloudsync_gui.infrastructure.kept_backups import TrashError
from cloudsync_gui.presentation.dialogs import BackupsDialog, CompareDialog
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


def recording(calls: list[list[KeptBackup]]) -> Callable[[list[KeptBackup]], int]:
    """A trash that only notes what it was given, and moves nothing."""

    def trash(chosen: list[KeptBackup]) -> int:
        calls.append(chosen)
        return 0

    return trash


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


def test_move_selected_files_to_the_trash(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = [
        kept(google_account, tmp_path, "a.txt"),
        kept(google_account, tmp_path, "b.txt"),
        kept(google_account, tmp_path, "c.txt"),
    ]
    trashed: list[list[KeptBackup]] = []

    def trash(chosen: list[KeptBackup]) -> int:
        trashed.append(chosen)
        for backup in chosen:
            found.remove(backup)
        return len(chosen)

    answers = Answers(monkeypatch, YES)
    dialog = BackupsDialog(
        [profile(google_account)], lambda _: list(found), trash=trash
    )
    qtbot.addWidget(dialog)
    first, second, third = found
    for row in (0, 2):
        item = dialog.backup_list.topLevelItem(row)
        assert item is not None
        item.setSelected(True)
    assert dialog.selected_backups() == [first, third]
    assert dialog.selected() is None
    assert not dialog.open_folder_button.isEnabled()
    assert dialog.trash_button.isEnabled()

    dialog.trash_button.click()

    assert trashed == [[first, third]]
    (question,) = answers.questions
    assert "Move 2 kept file(s) to the trash?" in question
    assert "recovered from the trash" in question
    assert [row[0] for row in rows(dialog)] == ["b.txt"]
    assert found == [second]
    assert dialog.message.text() == "2 file(s) were moved to the trash."


def test_nothing_goes_to_the_trash_without_confirming(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    Answers(monkeypatch, NO)
    trashed: list[list[KeptBackup]] = []
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "a.txt")],
        trash=recording(trashed),
    )
    qtbot.addWidget(dialog)
    dialog.trash_selected()
    assert trashed == []


def test_a_partial_move_to_the_trash_is_explained(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(_chosen: list[KeptBackup]) -> int:
        raise TrashError("/b/a.txt could not be moved to the trash", 1)

    answers = Answers(monkeypatch, YES)
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "a.txt")],
        trash=fail,
    )
    qtbot.addWidget(dialog)
    dialog.trash_selected()
    assert answers.warnings == [
        "1 file(s) were moved to the trash. The others were left in place: "
        "/b/a.txt could not be moved to the trash"
    ]


def test_a_synchronizing_account_cannot_move_to_the_trash(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers = Answers(monkeypatch, YES)
    trashed: list[list[KeptBackup]] = []
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "a.txt")],
        trash=recording(trashed),
        is_running=lambda _: True,
    )
    qtbot.addWidget(dialog)
    assert not dialog.trash_button.isEnabled()
    assert "is synchronizing" in dialog.trash_button.toolTip()
    dialog.trash_selected()
    assert answers.questions == []
    assert trashed == []


class LaterBackground:
    """Runs background work only when told to, to see the window meanwhile."""

    def __init__(self) -> None:
        self.waiting: list[tuple[Callable[[], object], Callable[[object], None]]] = []

    def __call__(
        self, work: Callable[[], object], on_done: Callable[[object], None]
    ) -> None:
        self.waiting.append((work, on_done))

    def finish(self, index: int = 0) -> None:
        work, on_done = self.waiting.pop(index)
        on_done(work())


def test_files_are_looked_for_in_the_background(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    background = LaterBackground()
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "plan.txt")],
        background=background,
    )
    qtbot.addWidget(dialog)
    assert dialog.message.text() == "Looking for kept files…"
    assert rows(dialog) == []
    background.finish()
    assert [row[0] for row in rows(dialog)] == ["plan.txt"]
    assert dialog.message.text() == "1 file(s) kept."


def test_only_the_latest_search_is_shown(
    qtbot: QtBot,
    google_account: CloudAccount,
    onedrive_account: CloudAccount,
    tmp_path: Path,
) -> None:
    background = LaterBackground()
    google, onedrive = profile(google_account), profile(onedrive_account)
    names = {google.id: "google.txt", onedrive.id: "onedrive.txt"}
    dialog = BackupsDialog(
        [google, onedrive],
        lambda who: [kept(who.account, tmp_path, names[who.id])],
        background=background,
    )
    qtbot.addWidget(dialog)
    dialog.account_choice.setCurrentIndex(1)
    background.finish(1)
    background.finish(0)
    assert [row[0] for row in rows(dialog)] == ["onedrive.txt"]


def test_a_search_ending_after_the_window_closed_is_ignored(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    background = LaterBackground()
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "plan.txt")],
        background=background,
    )
    qtbot.addWidget(dialog)
    dialog.reject()
    background.finish()
    assert rows(dialog) == []


def test_a_message_after_a_change_waits_for_the_new_list(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    background = LaterBackground()
    found = [kept(google_account, tmp_path, "plan.txt")]
    Answers(monkeypatch, YES)
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: list(found),
        restore=lambda _w, _b: found.clear(),
        background=background,
    )
    qtbot.addWidget(dialog)
    background.finish()
    dialog.restore_selected()
    assert dialog.message.text() == "Looking for kept files…"
    background.finish()
    assert rows(dialog) == []
    assert dialog.message.text() == "plan.txt was restored."


def test_onedrive_copies_are_only_shown(
    qtbot: QtBot,
    onedrive_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    copy = replace(
        kept(onedrive_account, tmp_path, "plan-laptop-safeBackup-0001.txt"),
        taken_at=None,
        beside_original=True,
    )
    other = kept(onedrive_account, tmp_path / "run", "notes.txt")
    answers = Answers(monkeypatch, YES)
    restored: list[KeptBackup] = []
    trashed: list[list[KeptBackup]] = []
    dialog = BackupsDialog(
        [profile(onedrive_account)],
        lambda _: [other, copy],
        restore=lambda _w, b: restored.append(b),
        trash=recording(trashed),
    )
    qtbot.addWidget(dialog)
    assert rows(dialog)[1][:2] == [
        "plan-laptop-safeBackup-0001.txt",
        "next to the file, by OneDrive",
    ]
    second = dialog.backup_list.topLevelItem(1)
    assert second is not None
    dialog.backup_list.setCurrentItem(second)
    assert dialog.selected() == copy
    assert dialog.open_folder_button.isEnabled()
    assert not dialog.restore_button.isEnabled()
    assert not dialog.trash_button.isEnabled()
    assert "File > Conflicts" in dialog.restore_button.toolTip()

    dialog.restore_selected()
    dialog.backup_list.selectAll()
    assert not dialog.trash_button.isEnabled()
    dialog.trash_selected()
    assert answers.questions == []
    assert restored == []
    assert trashed == []


class Shown:
    """Records the compare windows opened, instead of showing them."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.windows: list[CompareDialog] = []

        def exec_(viewer: CompareDialog) -> int:
            self.windows.append(viewer)
            return 0

        monkeypatch.setattr(CompareDialog, "exec", exec_)


def test_compare_a_kept_file_with_the_current_one(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "plan.txt").write_text("old\n", encoding="utf-8")
    current = tmp_path / "now.txt"
    current.write_text("new\n", encoding="utf-8")
    backup = kept(google_account, tmp_path, "plan.txt")
    shown = Shown(monkeypatch)
    asked: list[KeptBackup] = []

    def find_current(_who: AccountProfile, b: KeptBackup) -> Path | None:
        asked.append(b)
        return current

    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [backup],
        read_content=read_content,
        find_current=find_current,
    )
    qtbot.addWidget(dialog)
    assert dialog.compare_button.isEnabled()

    dialog.compare_button.click()

    assert asked == [backup]
    (viewer,) = shown.windows
    assert viewer.summary.text() == "1 difference(s)."
    header = viewer.diff_list.headerItem()
    assert [header.text(1), header.text(4)] == ["Kept copy", "Current file"]


def test_without_a_current_file_only_the_kept_one_is_shown(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "plan.txt").write_text("old\n", encoding="utf-8")
    shown = Shown(monkeypatch)
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "plan.txt")],
        read_content=read_content,
    )
    qtbot.addWidget(dialog)
    item = dialog.backup_list.topLevelItem(0)
    assert item is not None
    dialog.backup_list.itemDoubleClicked.emit(item, 0)
    (viewer,) = shown.windows
    assert viewer.text_view.toPlainText() == "old\n"


def test_compare_needs_exactly_one_file(
    qtbot: QtBot, google_account: CloudAccount, tmp_path: Path
) -> None:
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [
            kept(google_account, tmp_path, "a.txt"),
            kept(google_account, tmp_path, "b.txt"),
        ],
        read_content=read_content,
    )
    qtbot.addWidget(dialog)
    dialog.backup_list.selectAll()
    assert not dialog.compare_button.isEnabled()


def test_without_a_way_to_read_there_is_no_compare(
    qtbot: QtBot,
    google_account: CloudAccount,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (tmp_path / "docs").mkdir()
    opened: list[Path] = []

    def open_folder(folder: Path) -> bool:
        opened.append(folder)
        return True

    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [kept(google_account, tmp_path, "docs/a.txt")],
        open_folder=open_folder,
    )
    qtbot.addWidget(dialog)
    assert dialog.compare_button.isHidden()
    item = dialog.backup_list.topLevelItem(0)
    assert item is not None
    dialog.backup_list.itemDoubleClicked.emit(item, 0)
    assert opened == [tmp_path / "docs"]


HISTORY = {
    ProviderType.GOOGLE_DRIVE: "https://drive.example/versions",
    ProviderType.ONEDRIVE: "https://onedrive.example/",
}


class Informed:
    """Answers the online history explanation with ``button``."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, button: QMessageBox.StandardButton
    ) -> None:
        self.texts: list[str] = []
        self.warnings: list[str] = []

        def information(_parent: object, _title: str, text: str, *_: object) -> object:
            self.texts.append(text)
            return button

        monkeypatch.setattr(QMessageBox, "information", information)
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, _title, text, *_: self.warnings.append(text),
        )


@pytest.mark.parametrize(
    ("which", "words"),
    [(0, "Manage versions"), (1, "Version history")],
)
def test_online_history_explains_and_opens_the_service(
    qtbot: QtBot,
    google_account: CloudAccount,
    onedrive_account: CloudAccount,
    monkeypatch: pytest.MonkeyPatch,
    which: int,
    words: str,
) -> None:
    accounts = [profile(google_account), profile(onedrive_account)]
    informed = Informed(monkeypatch, QMessageBox.StandardButton.Open)
    opened: list[str] = []

    def open_url(url: str) -> bool:
        opened.append(url)
        return True

    dialog = BackupsDialog(
        accounts, lambda _: [], version_history_urls=HISTORY, open_url=open_url
    )
    qtbot.addWidget(dialog)
    dialog.account_choice.setCurrentIndex(which)
    assert dialog.online_history_button.isEnabled()

    dialog.online_history_button.click()

    (text,) = informed.texts
    assert words in text
    assert "lists only the copies kept on this computer" in text
    assert opened == [HISTORY[accounts[which].provider]]


def test_closing_the_explanation_opens_nothing(
    qtbot: QtBot, google_account: CloudAccount, monkeypatch: pytest.MonkeyPatch
) -> None:
    Informed(monkeypatch, QMessageBox.StandardButton.Close)
    opened: list[str] = []

    def open_url(url: str) -> bool:
        opened.append(url)
        return True

    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [],
        version_history_urls=HISTORY,
        open_url=open_url,
    )
    qtbot.addWidget(dialog)
    dialog.show_online_history()
    assert opened == []


def test_a_browser_that_does_not_open_is_explained(
    qtbot: QtBot, google_account: CloudAccount, monkeypatch: pytest.MonkeyPatch
) -> None:
    informed = Informed(monkeypatch, QMessageBox.StandardButton.Open)
    dialog = BackupsDialog(
        [profile(google_account)],
        lambda _: [],
        version_history_urls=HISTORY,
        open_url=lambda _: False,
    )
    qtbot.addWidget(dialog)
    dialog.show_online_history()
    assert informed.warnings == [
        "The browser could not be opened for https://drive.example/versions."
    ]


def test_online_history_only_where_a_page_is_known(
    qtbot: QtBot,
    google_account: CloudAccount,
    onedrive_account: CloudAccount,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    informed = Informed(monkeypatch, QMessageBox.StandardButton.Open)
    dialog = BackupsDialog(
        [profile(google_account), profile(onedrive_account)],
        lambda _: [],
        version_history_urls={ProviderType.GOOGLE_DRIVE: "https://drive.example/"},
    )
    qtbot.addWidget(dialog)
    assert dialog.online_history_button.isEnabled()
    dialog.account_choice.setCurrentIndex(1)
    assert not dialog.online_history_button.isEnabled()
    dialog.show_online_history()
    assert informed.texts == []

    without = BackupsDialog([profile(google_account)], lambda _: [])
    qtbot.addWidget(without)
    assert without.online_history_button.isHidden()
