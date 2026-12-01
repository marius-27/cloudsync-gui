"""The login-start option emits only explicit user changes."""

from pytestqt.qtbot import QtBot

from cloudsync_gui.presentation.views import MainWindow


def test_autostart_action_reflects_saved_state_and_emits(qtbot: QtBot) -> None:
    window = MainWindow(autostart_enabled=True)
    qtbot.addWidget(window)
    assert window.autostart_action.isChecked()
    with qtbot.waitSignal(window.autostart_change_requested) as emitted:
        window.autostart_action.trigger()
    assert emitted.args == [False]
