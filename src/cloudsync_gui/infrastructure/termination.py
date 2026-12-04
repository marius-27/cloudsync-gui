"""Termination requests from the system, turned into a clean quit (D36).

By default SIGTERM (a logout, ``kill``, systemd) and SIGHUP (the terminal
closed) end the process at once: engines are left running without the
application, and nothing is saved. SIGINT (Ctrl+C) raises
``KeyboardInterrupt`` only once Python code runs again, which in the Qt event
loop can be much later, and then anywhere.

A signal handler cannot safely call into Qt. Python instead writes the
number of each signal received to a "wakeup" socket (``signal.set_wakeup_fd``);
Qt watches that socket like any other, so the request arrives in the event
loop as an ordinary Qt signal, where the application can stop its engines
as it does for Quit.
"""

import logging
import signal
import socket
from collections.abc import Callable, Iterable
from types import FrameType
from typing import Any

from PySide6.QtCore import QObject, QSocketNotifier, Signal

_log = logging.getLogger(__name__)

TERMINATION_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)

type _Handler = Callable[[int, FrameType | None], Any] | int | signal.Handlers | None


def _note(signum: int, frame: FrameType | None) -> None:
    """Does nothing: Python itself writes ``signum`` to the wakeup socket."""


class TerminationSignals(QObject):
    """Emits :attr:`received` in the event loop for each signal received.

    Signals that were ignored when the application started stay ignored:
    ``nohup cloudsync-gui`` asks for the terminal closing to be ignored.
    Only one instance may be installed at a time (there is one wakeup
    socket per process).
    """

    received = Signal(int)
    """The number of the signal received, e.g. ``signal.SIGTERM``."""

    def __init__(
        self,
        signals: Iterable[signal.Signals] = TERMINATION_SIGNALS,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._signals = tuple(signals)
        self._previous: dict[signal.Signals, _Handler] = {}
        self._previous_wakeup_fd = -1
        self._reader: socket.socket | None = None
        self._writer: socket.socket | None = None
        self._notifier: QSocketNotifier | None = None

    @property
    def handled(self) -> tuple[signal.Signals, ...]:
        """The signals this instance turns into :attr:`received`."""
        return tuple(self._previous)

    def install(self) -> None:
        """Start handling the signals. Only from the main thread.

        Raises:
            RuntimeError: Already installed.
        """
        if self._reader is not None:
            raise RuntimeError("Termination signals are already handled")
        reader, writer = socket.socketpair()
        reader.setblocking(False)
        writer.setblocking(False)
        self._reader, self._writer = reader, writer
        # Never blocks a signal handler: if the socket were ever full, the
        # request already waiting in it is enough.
        self._previous_wakeup_fd = signal.set_wakeup_fd(
            writer.fileno(), warn_on_full_buffer=False
        )
        self._notifier = QSocketNotifier(
            reader.fileno(), QSocketNotifier.Type.Read, self
        )
        self._notifier.activated.connect(self._read)
        for signum in self._signals:
            previous = signal.getsignal(signum)
            if previous is signal.SIG_IGN:
                _log.info("%s stays ignored, as it was at start", signum.name)
                continue
            self._previous[signum] = previous
            signal.signal(signum, _note)

    def uninstall(self) -> None:
        """Give the signals back to the handlers they had before."""
        if self._reader is None or self._writer is None:
            return
        for signum, previous in self._previous.items():
            signal.signal(signum, previous)
        self._previous.clear()
        signal.set_wakeup_fd(self._previous_wakeup_fd)
        if self._notifier is not None:
            self._notifier.setEnabled(False)
            self._notifier.deleteLater()
            self._notifier = None
        self._reader.close()
        self._writer.close()
        self._reader = self._writer = None

    def _read(self) -> None:
        if self._reader is None:
            return
        try:
            data = self._reader.recv(64)
        except BlockingIOError:
            return
        for signum in data:
            if signum in self._previous:
                self.received.emit(signum)
