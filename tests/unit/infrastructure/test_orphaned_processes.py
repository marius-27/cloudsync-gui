"""Asking a process left by an earlier session to stop (D36)."""

import os
import signal
import subprocess
import sys

import pytest

from cloudsync_gui.infrastructure.processes.orphans import ask_to_stop


def test_the_process_ends_on_sigterm() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        ask_to_stop(child.pid)
        assert child.wait(timeout=10) == -signal.SIGTERM
    finally:
        child.kill()
        child.wait()


def test_a_process_already_gone_is_not_an_error() -> None:
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()  # reaped: its id names no process now
    ask_to_stop(child.pid)


@pytest.mark.parametrize("pid", [-1, 0, 1, os.getpid()])
def test_only_a_single_other_process_is_signalled(
    pid: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple[int, int]] = []
    monkeypatch.setattr(os, "kill", lambda *args: sent.append(args))
    with pytest.raises(ValueError, match="Refusing"):
        ask_to_stop(pid)
    assert sent == []
