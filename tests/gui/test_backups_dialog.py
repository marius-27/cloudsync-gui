"""Seeing the files kept aside, account by account (D37)."""

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtWidgets import QLabel, QMenu, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import AccountProfile, CloudAccount, KeptBackup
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
