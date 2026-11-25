"""Exclusive, crash-safe locks between instances of the application.

A lock is an open file with an ``flock`` on it. The kernel drops it when
the holder exits, even if it crashes, so no stale lock is ever left
behind. The descriptor is not inherited by engines the holder starts.
"""

import fcntl
import os
from pathlib import Path

from cloudsync_gui.infrastructure.permissions import PRIVATE_FILE_MODE


class Lock:
    """A held lock; :meth:`release` (or ending the process) frees it."""

    def __init__(self, descriptor: int) -> None:
        self._descriptor: int | None = descriptor

    def release(self) -> None:
        if self._descriptor is not None:
            os.close(self._descriptor)
            self._descriptor = None


def try_lock(path: Path) -> Lock | None:
    """Take the lock at ``path`` without waiting; None if someone holds it."""
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
    descriptor = os.open(path, flags, PRIVATE_FILE_MODE)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    return Lock(descriptor)
