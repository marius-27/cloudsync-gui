"""Choosing an account's folders in a tree with tick boxes (D26, D27)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from unittest.mock import patch

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox, QTreeWidgetItem
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    FolderListing,
    FolderListingFailure,
    ProviderType,
    SelectiveSync,
    SyncDirection,
    SyncTarget,
)
from cloudsync_gui.domain.models import selection as selection_module
from cloudsync_gui.presentation.dialogs import FolderSelectionDialog
from cloudsync_gui.presentation.views.main_window import MainWindow
from tests.gui.test_direction_dialog import profile as direction_profile

P = PurePosixPath
EVERYTHING = SelectiveSync()
ONLINE = {
    None: ("Work", "Photos", "Music"),
    P("Work"): ("New", "Old"),
    P("Work/Old"): (),
    P("Work/New"): (),
    P("Photos"): ("2023", "2024"),
    P("Music"): (),
}

type Callback = Callable[[FolderListing | FolderListingFailure], None]


@dataclass
class FakeCloud:
    """Answers at once (like OneDrive) or when told (like rclone)."""

    immediate: bool = True
    failures: dict[PurePosixPath | None, str] = field(default_factory=dict)
    pending: dict[PurePosixPath | None, Callback] = field(default_factory=dict)
    asked: list[PurePosixPath | None] = field(default_factory=list)
    cancelled: list[PurePosixPath | None] = field(default_factory=list)

    def __call__(
        self, folder: PurePosixPath | None, on_done: Callback
    ) -> Callable[[], None]:
        self.asked.append(folder)
        if self.immediate:
            on_done(self.answer(folder))
        else:
            self.pending[folder] = on_done
        return lambda: self.cancelled.append(folder)

    def answer(
        self, folder: PurePosixPath | None
    ) -> FolderListing | FolderListingFailure:
        if folder in self.failures:
            return FolderListingFailure(self.failures[folder])
        return FolderListing(folder, ONLINE.get(folder, ()))

    def reply(self, folder: PurePosixPath | None) -> None:
        self.pending.pop(folder)(self.answer(folder))


def profile(selection: SelectiveSync = EVERYTHING) -> AccountProfile:
    return AccountProfile(
        account=CloudAccount(
            id=AccountId("google-work"),
            display_name="Work <b>",
            provider=ProviderType.GOOGLE_DRIVE,
            sync_target=SyncTarget(
                local_path=Path("/home/u/Drive"),
                remote_path=P("/"),
                selection=selection,
            ),
        ),
        created_at=datetime(2026, 11, 30, tzinfo=UTC),
    )


def open_dialog(
    qtbot: QtBot, cloud: FakeCloud, selection: SelectiveSync = EVERYTHING
) -> FolderSelectionDialog:
    dialog = FolderSelectionDialog(profile(selection), cloud)
    qtbot.addWidget(dialog)
    return dialog


def item(dialog: FolderSelectionDialog, path: str) -> QTreeWidgetItem:
    found = dialog._find(P(path))
    assert found is not None, path
    return found


def names(dialog: FolderSelectionDialog, path: str | None = None) -> list[str]:
    parent = None if path is None else item(dialog, path)
    return [child.text(0) for child in dialog._children(parent)]


def accept(dialog: FolderSelectionDialog) -> SelectiveSync | None:
    dialog.ok_button.click()
    return dialog.selection


def test_lists_the_root_and_shows_the_account(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, FakeCloud())
    assert names(dialog) == ["Music", "Photos", "Work"]
    assert "Work &lt;b&gt;" in dialog.explanation.text()
    assert dialog.everything_button.isChecked()
    assert all(
        item(dialog, n).checkState(0) == Qt.CheckState.Checked for n in names(dialog)
    )


def test_sub_folders_are_listed_when_opened_once(qtbot: QtBot) -> None:
    cloud = FakeCloud()
    dialog = open_dialog(qtbot, cloud)
    assert cloud.asked == [None]
    item(dialog, "Work").setExpanded(True)
    item(dialog, "Work").setExpanded(False)
    item(dialog, "Work").setExpanded(True)
    assert names(dialog, "Work") == ["New", "Old"]
    assert cloud.asked == [None, P("Work")]


def test_ok_waits_for_the_first_listing(qtbot: QtBot) -> None:
    cloud = FakeCloud(immediate=False)
    dialog = open_dialog(qtbot, cloud)
    assert not dialog.ok_button.isEnabled()
    cloud.reply(None)
    assert dialog.ok_button.isEnabled()


def test_unticking_folders_excludes_them(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, FakeCloud())
    item(dialog, "Music").setCheckState(0, Qt.CheckState.Unchecked)
    item(dialog, "Work").setExpanded(True)
    item(dialog, "Work/Old").setCheckState(0, Qt.CheckState.Unchecked)
    assert item(dialog, "Work").checkState(0) == Qt.CheckState.PartiallyChecked
    assert accept(dialog) == SelectiveSync.everything_except("Music", "Work/Old")


def test_only_the_ticked_folders(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot, FakeCloud())
    dialog.only_button.setChecked(True)
    for name in ("Music", "Photos"):
        item(dialog, name).setCheckState(0, Qt.CheckState.Unchecked)
    assert accept(dialog) == SelectiveSync.only(["Work"])


def test_an_earlier_selection_is_shown(qtbot: QtBot) -> None:
    earlier = SelectiveSync.only(["Photos/2024", "Work"], ["Work/Old"])
    dialog = open_dialog(qtbot, FakeCloud(), earlier)
    assert dialog.only_button.isChecked()
    states = {n: item(dialog, n).checkState(0) for n in names(dialog)}
    assert states == {
        "Music": Qt.CheckState.Unchecked,
        "Photos": Qt.CheckState.PartiallyChecked,
        "Work": Qt.CheckState.PartiallyChecked,
    }
    item(dialog, "Photos").setExpanded(True)
    assert item(dialog, "Photos/2024").checkState(0) == Qt.CheckState.Checked
    assert item(dialog, "Photos/2023").checkState(0) == Qt.CheckState.Unchecked
    # Unchanged, even with Work never opened.
    assert accept(dialog) == earlier


def test_folders_the_selection_names_but_the_cloud_lacks_are_kept(
    qtbot: QtBot,
) -> None:
    earlier = SelectiveSync.everything_except("Archive", "Work/Gone")
    dialog = open_dialog(qtbot, FakeCloud(), earlier)
    assert names(dialog) == ["Archive", "Music", "Photos", "Work"]
    assert item(dialog, "Archive").font(0).italic()
    item(dialog, "Work").setExpanded(True)
    assert names(dialog, "Work") == ["Gone", "New", "Old"]
    assert accept(dialog) == earlier


def test_a_failure_is_shown_and_nothing_can_be_chosen(qtbot: QtBot) -> None:
    cloud = FakeCloud(failures={None: "Known after the first sync <i>"})
    dialog = open_dialog(qtbot, cloud)
    assert "Known after the first sync &lt;i&gt;" in dialog.status.text()
    assert not dialog.ok_button.isEnabled()


def test_a_folder_that_cannot_be_opened_explains_why(qtbot: QtBot) -> None:
    cloud = FakeCloud(failures={P("Work"): "network down"})
    dialog = open_dialog(qtbot, cloud)
    item(dialog, "Work").setExpanded(True)
    assert "network down" in dialog.status.text()
    assert item(dialog, "Work").childIndicatorPolicy() == (
        QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator
    )


def test_an_impossible_choice_is_explained_and_the_dialog_stays(
    qtbot: QtBot,
) -> None:
    dialog = open_dialog(qtbot, FakeCloud())
    dialog.only_button.setChecked(True)
    for name in names(dialog):
        item(dialog, name).setCheckState(0, Qt.CheckState.Unchecked)
    assert accept(dialog) is None
    assert "at least one" in dialog.status.text()
    assert dialog.result() == 0


def test_an_unopened_folder_that_cannot_be_kept_asks_to_open_it(
    qtbot: QtBot,
) -> None:
    dialog = open_dialog(qtbot, FakeCloud(), SelectiveSync.only(["Photos/2024"]))
    dialog.everything_button.setChecked(True)
    assert accept(dialog) is None
    assert "Open the folder Photos" in dialog.status.text()


@pytest.mark.parametrize("close", ["reject", "accept"])
def test_closing_cancels_listings_still_running(qtbot: QtBot, close: str) -> None:
    cloud = FakeCloud(immediate=False)
    dialog = open_dialog(qtbot, cloud)
    cloud.reply(None)
    item(dialog, "Work").setExpanded(True)
    getattr(dialog, close)()
    assert cloud.cancelled == [P("Work")]


def test_an_answer_after_closing_is_ignored(qtbot: QtBot) -> None:
    cloud = FakeCloud(immediate=False)
    dialog = open_dialog(qtbot, cloud)
    cloud.reply(None)
    item(dialog, "Work").setExpanded(True)
    dialog.tree.clear()  # the item is gone, as when the dialog is closing
    cloud.reply(P("Work"))
    assert names(dialog) == []


def test_sub_folders_follow_what_the_user_chose_for_their_folder(
    qtbot: QtBot,
) -> None:
    """Not the earlier selection: Work was unticked here, then opened."""
    dialog = open_dialog(qtbot, FakeCloud())
    item(dialog, "Work").setCheckState(0, Qt.CheckState.Unchecked)
    item(dialog, "Work").setExpanded(True)
    assert [item(dialog, f"Work/{n}").checkState(0) for n in ("New", "Old")] == [
        Qt.CheckState.Unchecked,
        Qt.CheckState.Unchecked,
    ]
    assert item(dialog, "Work").checkState(0) == Qt.CheckState.Unchecked
    assert accept(dialog) == SelectiveSync.everything_except("Work")


def test_each_folder_says_where_it_is_missing(qtbot: QtBot) -> None:
    def listing(folder: PurePosixPath | None, on_done: Callback) -> Callable[[], None]:
        on_done(
            FolderListing(
                folder,
                ("Both", "Here", "Online"),
                only_here=frozenset({"Here"}),
                only_online=frozenset({"Online"}),
                notice="The cloud is slow <b>",
            )
        )
        return lambda: None

    dialog = FolderSelectionDialog(profile(), listing)
    qtbot.addWidget(dialog)
    tips = {n: item(dialog, n).toolTip(0) for n in names(dialog)}
    assert tips == {
        "Both": "",
        "Here": "Only on this computer",
        "Online": "Only in the cloud",
    }
    assert dialog.status.text() == "The cloud is slow &lt;b&gt;"


def test_the_menu_opens_the_folders_of_the_chosen_account(
    qtbot: QtBot, monkeypatch: pytest.MonkeyPatch
) -> None:
    onedrive = direction_profile(SyncDirection.BIDIRECTIONAL)
    asked: list[AccountProfile] = []

    def browse(chosen: AccountProfile) -> FakeCloud:
        asked.append(chosen)
        return FakeCloud()

    window = MainWindow(list_accounts=lambda: [onedrive], browse_folders=browse)
    qtbot.addWidget(window)

    def untick_music(self: FolderSelectionDialog) -> int:
        item(self, "Music").setCheckState(0, Qt.CheckState.Unchecked)
        self.ok_button.click()
        return QDialog.DialogCode.Accepted.value

    with (
        patch.object(FolderSelectionDialog, "exec", untick_music),
        qtbot.waitSignal(window.selection_change_requested) as blocker,
    ):
        window.folders_action.trigger()
    assert asked == [onedrive]
    assert blocker.args == [onedrive, SelectiveSync.everything_except("Music")]

    # A service whose engine cannot apply a selection (as Google before D29).
    monkeypatch.setattr(
        selection_module, "SELECTIVE_SYNC_PROVIDERS", frozenset({ProviderType.ONEDRIVE})
    )
    google = direction_profile(SyncDirection.BIDIRECTIONAL, ProviderType.GOOGLE_DRIVE)
    window = MainWindow(list_accounts=lambda: [google], browse_folders=browse)
    qtbot.addWidget(window)
    with (
        patch.object(QMessageBox, "information") as information,
        # Never shown; if it were, it must not wait for a click.
        patch.object(
            FolderSelectionDialog, "exec", return_value=QDialog.DialogCode.Rejected
        ) as shown,
        qtbot.assertNotEmitted(window.selection_change_requested),
    ):
        window.folders_action.trigger()
    shown.assert_not_called()
    assert "not available" in information.call_args.args[2]
