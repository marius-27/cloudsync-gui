"""The dialog for choosing a cloud service."""

import pytest
from PySide6.QtWidgets import QDialog
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import ProviderType
from cloudsync_gui.presentation.dialogs import ProviderSelectionDialog


@pytest.fixture
def dialog(qtbot: QtBot) -> ProviderSelectionDialog:
    dialog = ProviderSelectionDialog(list(ProviderType))
    qtbot.addWidget(dialog)
    return dialog


def test_offers_every_given_provider(dialog: ProviderSelectionDialog) -> None:
    labels = [button.text() for button in dialog.radio_buttons.values()]
    assert labels == ["OneDrive", "Google Drive"]


def test_offers_only_given_providers(qtbot: QtBot) -> None:
    dialog = ProviderSelectionDialog([ProviderType.GOOGLE_DRIVE])
    qtbot.addWidget(dialog)
    assert list(dialog.radio_buttons) == [ProviderType.GOOGLE_DRIVE]


def test_nothing_selected_at_first(dialog: ProviderSelectionDialog) -> None:
    assert dialog.selected_provider is None
    assert not dialog.continue_button.isEnabled()


@pytest.mark.parametrize("provider", list(ProviderType))
def test_selecting_enables_continue(
    dialog: ProviderSelectionDialog, provider: ProviderType
) -> None:
    dialog.radio_buttons[provider].click()
    assert dialog.selected_provider is provider
    assert dialog.continue_button.isEnabled()


def test_only_one_provider_can_be_selected(dialog: ProviderSelectionDialog) -> None:
    dialog.radio_buttons[ProviderType.ONEDRIVE].click()
    dialog.radio_buttons[ProviderType.GOOGLE_DRIVE].click()
    assert not dialog.radio_buttons[ProviderType.ONEDRIVE].isChecked()
    assert dialog.selected_provider is ProviderType.GOOGLE_DRIVE


def test_continue_accepts(dialog: ProviderSelectionDialog) -> None:
    dialog.radio_buttons[ProviderType.ONEDRIVE].click()
    dialog.continue_button.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
