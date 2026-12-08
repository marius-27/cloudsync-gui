"""Only one copy runs at a time; a later one shows the first one's window."""

import socket
import stat
from pathlib import Path

from pytestqt.qtbot import QtBot

from cloudsync_gui.infrastructure.single_instance import (
    LOCK_FILE_NAME,
    SOCKET_FILE_NAME,
    claim_instance,
    show_running_instance,
)


def test_only_the_first_copy_claims_until_it_ends(qtbot: QtBot, tmp_path: Path) -> None:
    first = claim_instance(tmp_path)
    assert first is not None
    assert claim_instance(tmp_path) is None
    first.release()
    again = claim_instance(tmp_path)
    assert again is not None
    again.release()


def test_a_later_copy_asks_the_running_one_to_show(
    qtbot: QtBot, tmp_path: Path
) -> None:
    running = claim_instance(tmp_path)
    assert running is not None
    with qtbot.waitSignal(running.show_requested, timeout=2000):
        assert show_running_instance(tmp_path)
    running.release()


def test_nobody_answers_when_no_copy_runs(qtbot: QtBot, tmp_path: Path) -> None:
    assert not show_running_instance(tmp_path)


def test_a_socket_left_by_a_crash_does_not_block(qtbot: QtBot, tmp_path: Path) -> None:
    # A copy that crashed leaves its socket file; nobody listens on it.
    with socket.socket(socket.AF_UNIX) as left_behind:
        left_behind.bind(str(tmp_path / SOCKET_FILE_NAME))
    assert (tmp_path / SOCKET_FILE_NAME).is_socket()
    running = claim_instance(tmp_path)
    assert running is not None
    with qtbot.waitSignal(running.show_requested, timeout=2000):
        assert show_running_instance(tmp_path)
    running.release()


def test_lock_and_socket_are_private(qtbot: QtBot, tmp_path: Path) -> None:
    directory = tmp_path / "state"
    running = claim_instance(directory)
    assert running is not None
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / LOCK_FILE_NAME).stat().st_mode) == 0o600
    socket_mode = stat.S_IMODE((directory / SOCKET_FILE_NAME).stat().st_mode)
    assert socket_mode & 0o077 == 0
    running.release()
