"""QtProcessRunner against real processes.

Small Python scripts stand in for the sync engines, so these tests need
neither onedrive nor rclone and never touch the network.
"""

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputLine,
    OutputStream,
    ProcessResult,
    ProcessSpec,
    QtProcessHandle,
    QtProcessRunner,
)

PYTHON = Path(sys.executable)
TIMEOUT_MS = 5000

IGNORE_SIGTERM = """
import signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print("ready", flush=True)
time.sleep(60)
"""


def script(code: str, *arguments: str, **options: object) -> ProcessSpec:
    """A ProcessSpec that runs ``code`` with the test's Python."""
    return ProcessSpec(program=PYTHON, arguments=("-c", code, *arguments), **options)  # type: ignore[arg-type]


def wait_until(condition: Callable[[], bool], timeout_ms: int = TIMEOUT_MS) -> None:
    """Run the event loop until ``condition`` holds, or fail after a timeout."""
    deadline = time.monotonic() + timeout_ms / 1000
    while not condition():
        if time.monotonic() > deadline:
            pytest.fail("Timed out waiting for the process")
        loop = QEventLoop()
        QTimer.singleShot(10, loop.quit)
        loop.exec()


def is_alive(pid: int) -> bool:
    """Whether ``pid`` exists and is not a zombie."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().split()[2]
    except FileNotFoundError, ProcessLookupError:
        # The process ended, possibly while its /proc entry was being read.
        return False
    return state != "Z"


class Run:
    """Collects everything a started process reports."""

    def __init__(self, runner: QtProcessRunner, spec: ProcessSpec) -> None:
        self.lines: list[OutputLine] = []
        self.results: list[ProcessResult] = []
        self.lines_at_finish = -1
        handle = runner.start(spec, on_output=self.lines.append, on_finished=self._done)
        assert isinstance(handle, QtProcessHandle)
        self.handle = handle

    def _done(self, result: ProcessResult) -> None:
        self.lines_at_finish = len(self.lines)
        self.results.append(result)

    def wait(self) -> ProcessResult:
        wait_until(lambda: bool(self.results))
        return self.results[0]

    def wait_for_line(self, text: str) -> None:
        wait_until(lambda: any(line.text == text for line in self.lines))

    def texts(self, stream: OutputStream) -> list[str]:
        return [line.text for line in self.lines if line.stream is stream]


@pytest.fixture
def runner(qapp: QCoreApplication) -> QtProcessRunner:
    return QtProcessRunner()


class TestExit:
    def test_exit_code_zero_succeeds(self, runner: QtProcessRunner) -> None:
        result = Run(runner, script("pass")).wait()
        assert result.exit_status is ExitStatus.NORMAL
        assert result.exit_code == 0
        assert result.succeeded

    def test_non_zero_exit_code_is_reported(self, runner: QtProcessRunner) -> None:
        result = Run(runner, script("raise SystemExit(3)")).wait()
        assert result.exit_status is ExitStatus.NORMAL
        assert result.exit_code == 3
        assert not result.succeeded

    def test_missing_program_fails_to_start(self, runner: QtProcessRunner) -> None:
        run = Run(runner, ProcessSpec(program=Path("/nonexistent/onedrive")))
        assert run.results == []  # reported later, never inside start()

        result = run.wait()
        assert result.exit_status is ExitStatus.FAILED_TO_START
        assert result.error_message
        assert len(run.results) == 1

    def test_crash_is_reported(self, runner: QtProcessRunner) -> None:
        result = Run(
            runner, script("import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
        ).wait()
        assert result.exit_status is ExitStatus.CRASHED

    def test_start_does_not_wait_for_the_process(self, runner: QtProcessRunner) -> None:
        run = Run(runner, script("import time; time.sleep(5)"))
        assert run.handle.is_running
        assert runner.running_count == 1
        run.handle.stop(grace_period=1)
        run.wait()
        assert runner.running_count == 0


class TestInput:
    def test_arguments_are_passed_literally(self, runner: QtProcessRunner) -> None:
        tricky = ("a; rm -rf ~", "$HOME", "x y", "*", "'quoted'")
        run = Run(
            runner,
            script("import json, sys; print(json.dumps(sys.argv[1:]))", *tricky),
        )
        run.wait()
        assert json.loads(run.texts(OutputStream.STDOUT)[0]) == list(tricky)

    def test_environment_is_added(self, runner: QtProcessRunner) -> None:
        run = Run(
            runner,
            script(
                "import os; print(os.environ['CS_TEST'], 'PATH' in os.environ)",
                environment={"CS_TEST": "value"},
            ),
        )
        run.wait()
        assert run.texts(OutputStream.STDOUT) == ["value True"]

    def test_working_directory_is_used(
        self, runner: QtProcessRunner, tmp_path: Path
    ) -> None:
        run = Run(
            runner, script("import os; print(os.getcwd())", working_directory=tmp_path)
        )
        run.wait()
        assert run.texts(OutputStream.STDOUT) == [str(tmp_path)]


class TestOutput:
    def test_streams_are_separated(self, runner: QtProcessRunner) -> None:
        run = Run(
            runner,
            script(
                "import sys; print('Syncing: Raport ă.docx');"
                "sys.stderr.write('WARNING: slow\\n')"
            ),
        )
        run.wait()
        assert run.texts(OutputStream.STDOUT) == ["Syncing: Raport ă.docx"]
        assert run.texts(OutputStream.STDERR) == ["WARNING: slow"]

    def test_all_output_arrives_before_finish(self, runner: QtProcessRunner) -> None:
        run = Run(
            runner,
            script(
                "import sys\nfor i in range(500): print(i)\nsys.stdout.write('end')"
            ),
        )
        run.wait()
        assert run.lines_at_finish == 501
        assert run.texts(OutputStream.STDOUT)[-1] == "end"

    def test_result_keeps_last_error_lines(self, runner: QtProcessRunner) -> None:
        result = Run(
            runner,
            script(
                "import sys\nfor i in range(30): sys.stderr.write(f'error {i}\\n')\n"
                "raise SystemExit(1)"
            ),
        ).wait()
        assert result.error_output == tuple(f"error {i}" for i in range(10, 30))


class TestLifecycle:
    def test_stop_ends_process_as_stopped(self, runner: QtProcessRunner) -> None:
        run = Run(runner, script("import time; time.sleep(30)"))
        run.handle.stop(grace_period=5)
        run.handle.stop(grace_period=5)  # a second request changes nothing

        result = run.wait()
        assert result.exit_status is ExitStatus.STOPPED
        assert len(run.results) == 1

    def test_process_ignoring_sigterm_is_killed(self, runner: QtProcessRunner) -> None:
        run = Run(runner, script(IGNORE_SIGTERM))
        run.wait_for_line("ready")
        pid = run.handle.process_id

        started = time.monotonic()
        run.handle.stop(grace_period=0.3)
        result = run.wait()

        assert result.exit_status is ExitStatus.STOPPED
        # Qt timers may fire a few percent early, so allow a small margin.
        assert time.monotonic() - started >= 0.25
        assert not is_alive(pid)

    def test_stop_after_finish_does_nothing(self, runner: QtProcessRunner) -> None:
        run = Run(runner, script("pass"))
        run.wait()
        run.handle.stop()
        assert run.results[0].exit_status is ExitStatus.NORMAL

    def test_shutdown_leaves_no_process_behind(self, runner: QtProcessRunner) -> None:
        runs = [
            Run(runner, script(IGNORE_SIGTERM)),
            Run(runner, script(IGNORE_SIGTERM)),
            Run(runner, script("import time; time.sleep(30)")),
        ]
        for run in runs[:2]:
            run.wait_for_line("ready")
        pids = [run.handle.process_id for run in runs]

        runner.shutdown(grace_period=0.5)

        assert runner.running_count == 0
        assert all(run.results[0].exit_status is ExitStatus.STOPPED for run in runs)
        assert not any(is_alive(pid) for pid in pids)
        assert os.getpid()  # the test process itself is unaffected
