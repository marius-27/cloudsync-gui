"""Running slow, blocking work off the Qt thread, with the result back on it.

Providers take a :data:`Background` instead of starting threads
themselves, so tests can run the work at once, on their own thread.
"""

import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal, Slot

_log = logging.getLogger(__name__)

type Background = Callable[[Callable[[], object], Callable[[object], None]], None]
"""``run(work, on_done)``: ``work()`` somewhere that does not block the
event loop, then ``on_done(result)`` from the event loop. ``work`` must not
raise: an exception is only logged, and ``on_done`` is never called."""


class _Delivery(QObject):
    """Hands one result from a worker thread to the Qt thread."""

    done = Signal(object)

    def __init__(self, on_done: Callable[[object], None]) -> None:
        super().__init__()
        self._on_done = on_done
        # Created on the Qt thread: emitting from the worker queues the
        # call to this object's slot on the Qt event loop.
        self.done.connect(self._deliver)

    @Slot(object)
    def _deliver(self, result: object) -> None:
        _pending.discard(self)
        self._on_done(result)


_pending: set[_Delivery] = set()
"""Keeps deliveries alive until their result has been handed over."""


def in_thread(work: Callable[[], object], on_done: Callable[[object], None]) -> None:
    """Run ``work`` on a new daemon thread; call it from the Qt thread only."""
    delivery = _Delivery(on_done)
    _pending.add(delivery)

    def run() -> None:
        try:
            result = work()
        except Exception:
            _log.exception("Background work failed")
            _pending.discard(delivery)
            return
        delivery.done.emit(result)

    threading.Thread(target=run, name="cloudsync-background", daemon=True).start()
