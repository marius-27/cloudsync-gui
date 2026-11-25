"""Running something later on the event loop, cancellably.

Providers take a :data:`Scheduler` instead of creating timers themselves,
so tests can decide when "later" is without waiting in real time.
"""

from collections.abc import Callable

from PySide6.QtCore import QTimer

type Cancel = Callable[[], None]
type Scheduler = Callable[[float, Callable[[], None]], Cancel]
"""``schedule(seconds, callback)`` runs ``callback`` once, unless cancelled."""

_pending: set[QTimer] = set()
"""Keeps timers alive until they fire or are cancelled."""


def qt_schedule(seconds: float, callback: Callable[[], None]) -> Cancel:
    """Call ``callback`` from the Qt event loop after ``seconds``."""
    timer = QTimer()
    timer.setSingleShot(True)

    def fire() -> None:
        _pending.discard(timer)
        callback()

    def cancel() -> None:
        timer.stop()
        _pending.discard(timer)

    timer.timeout.connect(fire)
    _pending.add(timer)
    timer.start(max(0, round(seconds * 1000)))
    return cancel
