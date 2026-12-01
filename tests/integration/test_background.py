"""Blocking work runs off the Qt thread; its result comes back on it."""

import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from cloudsync_gui.infrastructure.background import in_thread


def run_loop_until(condition: object, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not condition():  # type: ignore[operator]
        if time.monotonic() > deadline:
            pytest.fail("Timed out waiting for the result")
        loop = QEventLoop()
        QTimer.singleShot(10, loop.quit)
        loop.exec()


def test_work_elsewhere_result_on_the_qt_thread(qapp: QCoreApplication) -> None:
    qt_thread = threading.current_thread()
    seen: dict[str, object] = {}

    def work() -> object:
        seen["work_thread"] = threading.current_thread()
        return 42

    def done(result: object) -> None:
        seen["result"] = result
        seen["done_thread"] = threading.current_thread()

    in_thread(work, done)
    run_loop_until(lambda: "result" in seen)
    assert seen["result"] == 42
    assert seen["work_thread"] is not qt_thread
    assert seen["done_thread"] is qt_thread


def test_failing_work_is_only_logged(
    qapp: QCoreApplication, caplog: pytest.LogCaptureFixture
) -> None:
    def work() -> object:
        raise RuntimeError("boom")

    results: list[object] = []
    in_thread(work, results.append)
    run_loop_until(lambda: "Background work failed" in caplog.text)
    assert results == []
