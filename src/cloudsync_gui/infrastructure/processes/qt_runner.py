"""Runs external programs with QProcess, without blocking the event loop."""

from collections import deque
from dataclasses import replace

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment

from cloudsync_gui.infrastructure.processes.contract import (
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
        self._process = process

    @property
    def spec(self) -> ProcessSpec:
        return self._spec

    @property
    def is_running(self) -> bool:
        return self._process.state() is not QProcess.ProcessState.NotRunning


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
            process.deleteLater()
            on_finished(replace(result, error_output=tuple(error_tail)))

        def on_process_finished(exit_code: int, status: QProcess.ExitStatus) -> None:
            if status is QProcess.ExitStatus.NormalExit:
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
        process.start()
        return handle

    @staticmethod
    def _environment_for(spec: ProcessSpec) -> QProcessEnvironment:
        environment = QProcessEnvironment.systemEnvironment()
        for name, value in spec.environment.items():
            environment.insert(name, value)
        return environment
