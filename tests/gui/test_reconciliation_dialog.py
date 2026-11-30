"""Confirming the first two-way synchronization."""

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from PySide6.QtWidgets import QDialogButtonBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    PreviewAction,
    PreviewFailure,
    PreviewTally,
    ProviderType,
    SelectiveSync,
    SyncDirection,
    SyncPreview,
    SyncTarget,
)
from cloudsync_gui.presentation.dialogs import ReconciliationDialog

PROFILE = AccountProfile(
    account=CloudAccount(
        id=AccountId("google-work"),
        display_name="Work <b>",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=SyncTarget(
            local_path=Path("/home/u/Google Drive"),
            remote_path=PurePosixPath("/Projects"),
        ),
    ),
    created_at=datetime(2026, 11, 27, tzinfo=UTC),
)
BACKUPS = Path("/home/u/.local/share/cloudsync-gui/backups")


def open_dialog(qtbot: QtBot) -> ReconciliationDialog:
    dialog = ReconciliationDialog(PROFILE, BACKUPS)
    qtbot.addWidget(dialog)
    return dialog


def test_explains_what_happens(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    text = dialog.explanation.text()
    assert "/home/u/Google Drive" in text
    assert "/Projects" in text
    assert str(BACKUPS) in text
    assert "Nothing is deleted" in text
    assert "Work &lt;b&gt;" in text  # the name is shown, never interpreted


def test_start_needs_the_dry_run_and_the_tick(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert not dialog.start_button.isEnabled()
    assert not dialog.confirmed
    dialog.understood.setChecked(True)
    assert dialog.understood.isChecked()
    assert not dialog.start_button.isEnabled()  # still checking
    dialog.show_preview(SyncPreview())
    assert dialog.start_button.isEnabled()
    dialog.understood.setChecked(False)
    assert not dialog.start_button.isEnabled()


def test_the_dry_run_result_is_shown(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    assert "Checking what would change" in dialog.preview_label.text()
    tally = PreviewTally()
    for path in ("a.txt", "b.txt", "c.txt"):
        tally.add(PreviewAction.UPLOAD, path)
    tally.add(PreviewAction.DOWNLOAD, "report <1>.pdf")
    dialog.show_preview(tally.result())
    text = dialog.preview_label.text()
    assert "3 file(s) uploaded: a.txt, b.txt, c.txt" in text
    assert "1 file(s) downloaded: report &lt;1&gt;.pdf" in text
    assert "deleted" not in text


def test_deletions_are_made_to_stand_out(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    tally = PreviewTally()
    for number in range(12):
        tally.add(PreviewAction.DELETE_ONLINE, f"old-{number}.txt")
    dialog.show_preview(tally.result())
    text = dialog.preview_label.text()
    assert "<b>12 file(s) deleted online</b>" in text
    assert text.count("old-") == 8 and "…" in text  # a few examples only


def test_a_failed_dry_run_still_lets_the_user_decide(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    dialog.understood.setChecked(True)
    dialog.show_preview(PreviewFailure("rclone is missing"))
    assert "could not be checked: rclone is missing" in dialog.preview_label.text()
    assert dialog.start_button.isEnabled()


def test_closing_stops_the_dry_run(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    stopped: list[bool] = []
    dialog.preview_started(lambda: stopped.append(True))
    dialog.reject()
    assert stopped == [True]


def test_a_finished_dry_run_is_not_stopped_again(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    stopped: list[bool] = []
    dialog.preview_started(lambda: stopped.append(True))
    dialog.show_preview(SyncPreview())
    dialog.reject()
    assert stopped == []


def test_cancel_is_the_default(qtbot: QtBot) -> None:
    dialog = open_dialog(qtbot)
    buttons = dialog.findChild(QDialogButtonBox)
    assert buttons is not None
    cancel = buttons.button(QDialogButtonBox.StandardButton.Cancel)
    assert cancel.isDefault()
    assert not dialog.start_button.autoDefault()


ONEDRIVE_PROFILE = AccountProfile(
    account=CloudAccount(
        id=AccountId("onedrive-personal"),
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(
            local_path=Path("/home/u/OneDrive"), remote_path=PurePosixPath("/")
        ),
    ),
    created_at=datetime(2026, 11, 28, tzinfo=UTC),
)


def test_onedrive_explains_its_own_merge(qtbot: QtBot) -> None:
    dialog = ReconciliationDialog(ONEDRIVE_PROFILE, BACKUPS)
    qtbot.addWidget(dialog)
    text = dialog.explanation.text()
    assert "/home/u/OneDrive" in text
    assert "every file in this folder is uploaded" in text
    assert "Nothing is deleted" in text
    assert "safeBackup" in text  # what the client does with differing files
    assert str(BACKUPS) not in text  # rclone's backups play no part
    assert "Google" not in text
    assert "merged" in dialog.understood.text()
    assert not dialog.start_button.isEnabled()


def test_the_reason_is_shown_first_and_never_interpreted(qtbot: QtBot) -> None:
    reason = "The folders chosen {for} this account changed <b>"
    dialog = ReconciliationDialog(ONEDRIVE_PROFILE, BACKUPS, reason=reason)
    qtbot.addWidget(dialog)
    text = dialog.explanation.text()
    assert text.startswith("<p>The folders chosen {for} this account changed &lt;b&gt;")


def test_a_selection_is_explained(qtbot: QtBot) -> None:
    chosen = ONEDRIVE_PROFILE.with_selection(SelectiveSync.only(["Work"]))
    dialog = ReconciliationDialog(chosen, BACKUPS)
    qtbot.addWidget(dialog)
    assert "Folders left out stay on this computer" in dialog.explanation.text()
    plain = ReconciliationDialog(ONEDRIVE_PROFILE, BACKUPS)
    qtbot.addWidget(plain)
    assert "left out" not in plain.explanation.text()


@pytest.mark.parametrize(
    "direction", [SyncDirection.DOWNLOAD_ONLY, SyncDirection.UPLOAD_ONLY]
)
def test_one_way_onedrive_accounts_are_compared_not_merged(
    qtbot: QtBot, direction: SyncDirection
) -> None:
    one_way = ONEDRIVE_PROFILE.with_direction(direction).with_selection(
        SelectiveSync.only(["Work"])
    )
    dialog = ReconciliationDialog(one_way, BACKUPS)
    qtbot.addWidget(dialog)
    text = dialog.explanation.text()
    assert "one direction only" in text
    assert "Nothing is deleted" in text
    assert "uploaded" not in text
    assert "compared again" in dialog.understood.text()
