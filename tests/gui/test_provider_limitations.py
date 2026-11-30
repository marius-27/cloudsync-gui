"""The help menu explains limitations for each supported service."""

from unittest.mock import patch

from PySide6.QtWidgets import QDialog, QPlainTextEdit
from pytestqt.qtbot import QtBot

from cloudsync_gui.presentation.dialogs.provider_limitations_dialog import (
    ProviderLimitationsDialog,
)
from cloudsync_gui.presentation.views import MainWindow


def test_limitations_are_available_from_help(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    with patch.object(
        ProviderLimitationsDialog, "exec", return_value=QDialog.DialogCode.Rejected
    ) as show:
        window.limitations_action.trigger()
        show.assert_called_once()


def test_limitations_explain_known_risks(qtbot: QtBot) -> None:
    dialog = ProviderLimitationsDialog()
    qtbot.addWidget(dialog)
    assert [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())] == [
        "Google Drive",
        "OneDrive",
    ]
    google = dialog.tabs.widget(0)
    one_drive = dialog.tabs.widget(1)
    assert isinstance(google, QPlainTextEdit) and google.isReadOnly()
    assert isinstance(one_drive, QPlainTextEdit) and one_drive.isReadOnly()
    assert "delete the original online document" in google.toPlainText()
    assert "duplicate" in google.toPlainText()
    assert "Personal Vault" in one_drive.toPlainText()
    assert "not a complete scan" in one_drive.toPlainText()
