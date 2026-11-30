"""Choosing the export format requires explicit confirmation."""

from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from PySide6.QtWidgets import QInputDialog, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import AccountProfile, CloudAccount, GoogleExportFormat
from cloudsync_gui.presentation.views import MainWindow


@pytest.mark.parametrize("confirmed", [True, False])
def test_format_choice_confirmation(
    qtbot: QtBot, google_account: CloudAccount, confirmed: bool
) -> None:
    profile = AccountProfile(account=google_account, created_at=datetime.now(UTC))
    window = MainWindow(list_accounts=lambda: [profile])
    qtbot.addWidget(window)
    results: list[tuple[object, object]] = []
    window.google_export_change_requested.connect(lambda a, b: results.append((a, b)))
    choice = "OpenDocument (ODT, ODS, ODP)"
    answer = (
        QMessageBox.StandardButton.Yes
        if confirmed
        else QMessageBox.StandardButton.Cancel
    )
    with (
        patch.object(QInputDialog, "getItem", return_value=(choice, True)),
        patch.object(QMessageBox, "warning", return_value=answer) as warning,
    ):
        window.google_export_action.trigger()
    assert results == (
        [(profile, GoogleExportFormat.OPEN_DOCUMENT)] if confirmed else []
    )
    assert "delete the online document" in warning.call_args.args[2]
