"""Runs external programs with QProcess, without blocking the event loop."""

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment

from cloudsync_gui.infrastructure.processes.contract import (
    ExitStatus,
    FinishedCallback,
    ProcessHandle,
    ProcessResult,
    ProcessRunner,
    ProcessSpec,
)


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
        self, spec: ProcessSpec, *, on_finished: FinishedCallback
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

        def report(result: ProcessResult) -> None:
            if self._active.pop(process, None) is None:
                return  # already reported; Qt can emit both signals on failure
            process.deleteLater()
            on_finished(result)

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
