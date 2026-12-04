"""Engines left running by a CloudSync GUI that ended unexpectedly (D36).

A child process outlives its parent: when the application crashes or is
killed, the OneDrive client or rclone it started goes on. The next run of
the account finds it working on the account's own private settings while
the application holds the account's lock, so no living window of the
application can own it: it is asked to stop (SIGTERM), which both engines
answer by ending cleanly, and the run is tried again a little later.
"""

import logging
import os
import signal
from collections.abc import Callable

_log = logging.getLogger(__name__)

type Terminator = Callable[[int], None]
"""Asks the process with this id to stop."""


def ask_to_stop(pid: int) -> None:
    """Send SIGTERM to ``pid``; a process already gone is not an error.

    Only a single other process is ever signalled: 0 and negative ids name
    process groups (-1: every process the user owns), 1 is the init process.
    """
    if pid <= 1 or pid == os.getpid():
        raise ValueError(f"Refusing to stop process {pid}")
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    _log.warning("Asked process %d, left by an earlier session, to stop", pid)
