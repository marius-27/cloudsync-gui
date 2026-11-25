"""Runs external programs with QProcess, without blocking the event loop."""

import logging
import time
from collections import deque
from dataclasses import replace

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QTimer

from cloudsync_gui.infrastructure.processes.contract import (
    DEFAULT_GRACE_PERIOD,
    ERROR_TAIL_LINES,
    ExitStatus,
    FinishedCallback,
    OutputCallback,
    OutputLine,
    OutputStream,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)

_log = logging.getLogger(__name__)

KILL_WAIT_MS = 1000
"""How long to wait for the system to remove a killed process."""


class LineSplitter:
    """Turns chunks of bytes into complete text lines.

    A process writes in arbitrary chunks: one read may end in the middle of a
    line, or even in the middle of a multi-byte UTF-8 character. Bytes are
    therefore kept until a newline arrives, and only whole lines are decoded.
    """

    def __init__(self) -> None:
        self._pending = b""

    def feed(self, data: bytes) -> list[str]:
        """Add ``data`` and return the lines it completed."""
        *complete, self._pending = (self._pending + data).split(b"\n")
        return [self._decode(line) for line in complete]

    def flush(self) -> list[str]:
        """Return the last line if it had no trailing newline."""
        rest, self._pending = self._pending, b""
        return [self._decode(rest)] if rest else []

    @staticmethod
    def _decode(line: bytes) -> str:
        return line.decode("utf-8", errors="replace").removesuffix("\r")


class QtProcessHandle(ProcessHandle):
    """A process started by :class:`QtProcessRunner`."""

    def __init__(self, spec: ProcessSpec, process: QProcess) -> None:
        self._spec = spec
        self._process: QProcess | None = process
        self.stop_requested = False

    @property
    def spec(self) -> ProcessSpec:
        return self._spec

    @property
    def is_running(self) -> bool:
        return (
            self._process is not None
            and self._process.state() is not QProcess.ProcessState.NotRunning
        )

    @property
    def process_id(self) -> int:
        """The operating system's id for the process, or 0 if not running."""
        return self._process.processId() if self._process is not None else 0

    def stop(self, *, grace_period: float = DEFAULT_GRACE_PERIOD) -> None:
        if self._process is None or not self.is_running or self.stop_requested:
            return
        self.stop_requested = True
        self._process.terminate()

        # The timer belongs to the QProcess, so it is destroyed together with
        # it and can never fire for a process that has already been cleaned up.
        kill_timer = QTimer(self._process)
        kill_timer.setSingleShot(True)
        kill_timer.timeout.connect(self._kill_if_running)
        kill_timer.start(round(grace_period * 1000))

    def release(self) -> None:
        """Forget the QProcess once it has ended and is about to be deleted.

        Qt deletes the QProcess later; touching it after that would raise
        ``RuntimeError: Internal C++ object already deleted``.
        """
        self._process = None

    def _kill_if_running(self) -> None:
        if self._process is not None and self.is_running:
            self._process.kill()


class QtProcessRunner(ProcessRunner):
    """Starts programs with QProcess.

    QProcess runs the program directly, never through a shell, and reports
    progress through signals handled by the Qt event loop, so the interface
    keeps responding while engines run.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        self._parent = parent
        self._active: dict[QProcess, QtProcessHandle] = {}

    @property
    def running_count(self) -> int:
        """How many started processes have not reported their end yet."""
        return len(self._active)

    def start(
        self,
        spec: ProcessSpec,
        *,
        on_finished: FinishedCallback,
        on_output: OutputCallback | None = None,
    ) -> ProcessHandle:
        process = QProcess(self._parent)
        process.setProgram(str(spec.program))
        process.setArguments(list(spec.arguments))
        if spec.working_directory is not None:
            process.setWorkingDirectory(str(spec.working_directory))
        process.setProcessEnvironment(self._environment_for(spec))
        # An engine that asks a question (e.g. "[Y/N]") gets end-of-file at
        # once instead of waiting forever for an answer nobody can type.
        process.setStandardInputFile(QProcess.nullDevice())

        handle = QtProcessHandle(spec, process)
        # Keep a reference until the end; otherwise Python could delete the
        # QProcess while the program is still running.
        self._active[process] = handle

        splitters = {
            OutputStream.STDOUT: LineSplitter(),
            OutputStream.STDERR: LineSplitter(),
        }
        error_tail: deque[str] = deque(maxlen=ERROR_TAIL_LINES)

        def deliver(stream: OutputStream, lines: list[str]) -> None:
            for text in lines:
                if stream is OutputStream.STDERR:
                    error_tail.append(text)
                if on_output is not None:
                    on_output(OutputLine(stream, text))

        def read_stdout() -> None:
            data = bytes(process.readAllStandardOutput().data())
            deliver(OutputStream.STDOUT, splitters[OutputStream.STDOUT].feed(data))

        def read_stderr() -> None:
            data = bytes(process.readAllStandardError().data())
            deliver(OutputStream.STDERR, splitters[OutputStream.STDERR].feed(data))

        def report(result: ProcessResult) -> None:
            if self._active.pop(process, None) is None:
                return  # already reported; Qt can emit both signals on failure
            # Deliver anything still buffered before announcing the end.
            read_stdout()
            read_stderr()
            for stream, splitter in splitters.items():
                deliver(stream, splitter.flush())
            handle.release()
            process.deleteLater()
            final = replace(result, error_output=tuple(error_tail))
            level = logging.INFO if final.succeeded else logging.WARNING
            _log.log(
                level,
                "%s ended: %s, exit code %s%s",
                spec.program.name,
                final.exit_status.value,
                final.exit_code,
                f"; last error: {final.error_output[-1]}" if final.error_output else "",
            )
            on_finished(final)

        def on_process_finished(exit_code: int, status: QProcess.ExitStatus) -> None:
            if handle.stop_requested:
                # Whether it exited cleanly on SIGTERM or had to be killed, it
                # ended because we asked; keep the exit code if there is one.
                normal = status is QProcess.ExitStatus.NormalExit
                report(
                    ProcessResult(
                        exit_status=ExitStatus.STOPPED,
                        exit_code=exit_code if normal else None,
                    )
                )
            elif status is QProcess.ExitStatus.NormalExit:
                report(
                    ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=exit_code)
                )
            else:
                report(
                    ProcessResult(
                        exit_status=ExitStatus.CRASHED,
                        error_message=process.errorString(),
                    )
                )

        def on_error(error: QProcess.ProcessError) -> None:
            if error is QProcess.ProcessError.FailedToStart:
                report(
                    ProcessResult(
                        exit_status=ExitStatus.FAILED_TO_START,
                        error_message=process.errorString(),
                    )
                )

        process.readyReadStandardOutput.connect(read_stdout)
        process.readyReadStandardError.connect(read_stderr)
        process.finished.connect(on_process_finished)
        process.errorOccurred.connect(on_error)
        _log.info("Starting %s", spec.display_command())
        process.start()
        return handle

    @staticmethod
    def _environment_for(spec: ProcessSpec) -> QProcessEnvironment:
        environment = QProcessEnvironment.systemEnvironment()
        prefixes = spec.removed_environment_prefixes
        for name in environment.keys():  # noqa: SIM118 - not a dict
            if prefixes and name.startswith(prefixes):
                environment.remove(name)
        for name, value in spec.environment.items():
            environment.insert(name, value)
        for name, secret in spec.secret_environment.items():
            environment.insert(name, secret.reveal())
        return environment

    def shutdown(self, *, grace_period: float = DEFAULT_GRACE_PERIOD) -> None:
        processes = list(self._active.items())
        for _, handle in processes:
            handle.stop(grace_period=grace_period)

        # All processes got the request at the same time, so they share one
        # deadline: a process that exits quickly gives the others no less time.
        deadline = time.monotonic() + grace_period
        for process, _ in processes:
            remaining_ms = max(0, round((deadline - time.monotonic()) * 1000))
            if not process.waitForFinished(remaining_ms):
                process.kill()
                process.waitForFinished(KILL_WAIT_MS)
