"""The user chooses where the application exports its log."""

from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QFileDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.presentation.views import MainWindow


def test_export_uses_the_user_selected_destination(
    qtbot: QtBot, tmp_path: Path
) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    destination = tmp_path / "export.txt"
    with (
        patch.object(
            QFileDialog, "getSaveFileName", return_value=(str(destination), "")
        ),
        qtbot.waitSignal(window.export_logs_requested) as emitted,
    ):
        window.export_logs_action.trigger()
    assert emitted.args == [destination]


def test_cancelling_export_does_not_emit(qtbot: QtBot) -> None:
    window = MainWindow()
    qtbot.addWidget(window)
    with (
        patch.object(QFileDialog, "getSaveFileName", return_value=("", "")),
        qtbot.assertNotEmitted(window.export_logs_requested),
    ):
        window.export_logs_action.trigger()
