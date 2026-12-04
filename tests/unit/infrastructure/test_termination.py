"""Termination signals reach the event loop instead of ending the process (D36).

Real signals are sent to this test process. Every test gives the handlers
back, so pytest's own Ctrl+C handling is left as it was.
"""

import os
import signal
from collections.abc import Iterator
from types import FrameType

import pytest
from pytestqt.qtbot import QtBot

from cloudsync_gui.infrastructure.termination import (
    TERMINATION_SIGNALS,
    TerminationSignals,
)


@pytest.fixture
def termination(qtbot: QtBot) -> Iterator[TerminationSignals]:
    handlers = {signum: signal.getsignal(signum) for signum in TERMINATION_SIGNALS}
    bridge = TerminationSignals()
    bridge.install()
    yield bridge
    bridge.uninstall()
    for signum, handler in handlers.items():
        signal.signal(signum, handler)


def send(signum: signal.Signals) -> None:
    os.kill(os.getpid(), signum)


@pytest.mark.parametrize("signum", TERMINATION_SIGNALS, ids=lambda s: s.name)
def test_each_signal_arrives_in_the_event_loop(
    qtbot: QtBot, termination: TerminationSignals, signum: signal.Signals
) -> None:
    with qtbot.waitSignal(termination.received, timeout=2000) as blocker:
        send(signum)
    assert blocker.args == [signum]  # and this process is still alive


def test_signals_in_a_row_each_arrive(
    qtbot: QtBot, termination: TerminationSignals
) -> None:
    received: list[int] = []
    termination.received.connect(received.append)
    send(signal.SIGTERM)
    send(signal.SIGINT)
    qtbot.waitUntil(lambda: len(received) == 2, timeout=2000)
    assert received == [signal.SIGTERM, signal.SIGINT]


def test_other_signals_are_not_taken_for_termination(
    qtbot: QtBot, termination: TerminationSignals
) -> None:
    # Python writes every signal it handles to the wakeup socket.
    seen: list[int] = []
    previous = signal.signal(signal.SIGUSR1, lambda signum, _: seen.append(signum))
    try:
        with qtbot.assertNotEmitted(termination.received, wait=200):
            send(signal.SIGUSR1)
    finally:
        signal.signal(signal.SIGUSR1, previous)
    assert seen == [signal.SIGUSR1]


def test_a_signal_ignored_at_start_stays_ignored(qtbot: QtBot) -> None:
    """``nohup cloudsync-gui``: closing the terminal must not end it."""
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    bridge = TerminationSignals()
    try:
        bridge.install()
        assert signal.SIGHUP not in bridge.handled
        assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
        with qtbot.assertNotEmitted(bridge.received, wait=200):
            send(signal.SIGHUP)
    finally:
        bridge.uninstall()
        signal.signal(signal.SIGHUP, previous)


def test_uninstall_gives_everything_back(qtbot: QtBot) -> None:
    calls: list[int] = []

    def own(signum: int, frame: FrameType | None) -> None:
        calls.append(signum)

    previous = signal.signal(signal.SIGTERM, own)
    bridge = TerminationSignals(signals=(signal.SIGTERM,))
    try:
        bridge.install()
        assert signal.getsignal(signal.SIGTERM) is not own
        bridge.uninstall()
        assert signal.getsignal(signal.SIGTERM) is own
        assert signal.set_wakeup_fd(-1) == -1  # no wakeup socket left behind
        send(signal.SIGTERM)
        assert calls == [signal.SIGTERM]
    finally:
        signal.signal(signal.SIGTERM, previous)


def test_installing_twice_is_refused(termination: TerminationSignals) -> None:
    with pytest.raises(RuntimeError):
        termination.install()


def test_uninstalling_twice_does_nothing(qtbot: QtBot) -> None:
    previous = signal.getsignal(signal.SIGTERM)
    bridge = TerminationSignals(signals=(signal.SIGTERM,))
    bridge.install()
    bridge.uninstall()
    bridge.uninstall()
    assert signal.getsignal(signal.SIGTERM) is previous
