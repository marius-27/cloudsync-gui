"""What it means to run an external program, independent of how it is done.

Provider adapters depend on these abstractions, not on QProcess, so they can
be tested with a fake runner and no real sync engine installed.
"""

import shlex
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from cloudsync_gui.domain.models import Secret


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessSpec:
    """A program and the exact arguments to run it with.

    Arguments are passed to the program one by one and never through a
    shell, so a file name such as ``a; rm -rf ~`` stays a plain argument
    instead of becoming a second command.
    """

    program: Path
    arguments: tuple[str, ...] = ()
    working_directory: Path | None = None
    environment: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    """Extra variables added to the inherited environment."""
    secret_environment: Mapping[str, Secret] = field(
        default_factory=lambda: MappingProxyType({})
    )
    """Variables holding secrets, such as a configuration password.

    The environment of a process is readable only by its own user, unlike
    its command line. Being :class:`Secret`, the values show as ``***``
    whenever the spec is printed or logged.
    """
    removed_environment_prefixes: tuple[str, ...] = ()
    """Inherited variables whose names start with one of these are dropped.

    Some engines read settings from the environment (rclone turns every
    ``RCLONE_*`` variable into an option, even a whole remote), so the
    user's shell settings could otherwise change what a command does.
    """

    def __post_init__(self) -> None:
        if not self.program.is_absolute():
            raise ValueError(f"Program path must be absolute: {self.program}")
        if not isinstance(self.arguments, tuple):
            raise TypeError("Arguments must be a tuple of strings")
        if any("\0" in argument for argument in self.arguments):
            raise ValueError("Arguments must not contain NUL characters")
        if not isinstance(self.removed_environment_prefixes, tuple) or not all(
            self.removed_environment_prefixes
        ):
            raise ValueError("Removed environment prefixes must be non-empty strings")
        if (
            self.working_directory is not None
            and not self.working_directory.is_absolute()
        ):
            raise ValueError(
                f"Working directory must be absolute: {self.working_directory}"
            )
        if not all(isinstance(v, Secret) for v in self.secret_environment.values()):
            raise TypeError("Secret environment values must be Secret objects")
        object.__setattr__(
            self, "environment", MappingProxyType(dict(self.environment))
        )
        object.__setattr__(
            self, "secret_environment", MappingProxyType(dict(self.secret_environment))
        )

    def display_command(self) -> str:
        """The command as a shell-quoted string, for logs only. Never executed."""
        return shlex.join([str(self.program), *self.arguments])


class ExitStatus(StrEnum):
    """How a process ended."""

    NORMAL = "normal"
    """It exited by itself and returned an exit code."""
    CRASHED = "crashed"
    """It was killed by a signal or crashed, without being asked to stop."""
    STOPPED = "stopped"
    """It ended after the application asked it to stop, cleanly or killed."""
    FAILED_TO_START = "failed_to_start"
    """It never ran, for example because the program is missing."""


class OutputStream(StrEnum):
    """Which output channel a line came from."""

    STDOUT = "stdout"
    STDERR = "stderr"


@dataclass(frozen=True, slots=True)
class OutputLine:
    """One complete line written by a process, without the line ending."""

    stream: OutputStream
    text: str


DEFAULT_GRACE_PERIOD = 10.0
"""Seconds a process gets to exit cleanly before it is killed."""

ERROR_TAIL_LINES = 20
"""How many of the last stderr lines a ProcessResult keeps."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ProcessResult:
    """The outcome of a finished process."""

    exit_status: ExitStatus
    exit_code: int | None = None
    error_message: str | None = None
    error_output: tuple[str, ...] = ()
    """The last lines the process wrote to stderr, to explain a failure."""

    @property
    def succeeded(self) -> bool:
        """True only for a normal exit with code 0."""
        return self.exit_status is ExitStatus.NORMAL and self.exit_code == 0


type FinishedCallback = Callable[[ProcessResult], None]
"""Called once, when the process has ended or failed to start."""

type OutputCallback = Callable[[OutputLine], None]
"""Called for every complete line the process writes, in order."""


class ProcessHandle(ABC):
    """A process that has been started."""

    @property
    @abstractmethod
    def spec(self) -> ProcessSpec:
        """What was started."""

    @property
    @abstractmethod
    def is_running(self) -> bool:
        """Whether the process is still running."""

    @abstractmethod
    def stop(self, *, grace_period: float = DEFAULT_GRACE_PERIOD) -> None:
        """Ask the process to exit, and kill it if it is still running later.

        First the process is asked politely (SIGTERM), so an engine can finish
        the file it is writing and save its state. After ``grace_period``
        seconds it is killed (SIGKILL). Returns immediately; the end is
        reported through ``on_finished`` with ``ExitStatus.STOPPED``.
        Stopping a process that already ended does nothing.
        """


class ProcessRunner(ABC):
    """Starts external programs without blocking the caller."""

    @abstractmethod
    def start(
        self,
        spec: ProcessSpec,
        *,
        on_finished: FinishedCallback,
        on_output: OutputCallback | None = None,
    ) -> ProcessHandle:
        """Start ``spec`` and return immediately.

        ``on_output`` receives each line of stdout and stderr as it arrives.
        ``on_finished`` is called later, from the event loop, exactly once,
        after every line has been delivered. A program that cannot be started
        is reported through ``on_finished`` with ``ExitStatus.FAILED_TO_START``,
        not by raising.
        """

    @abstractmethod
    def shutdown(self, *, grace_period: float = DEFAULT_GRACE_PERIOD) -> None:
        """Stop every running process and wait until all of them have ended.

        Meant for application exit, so that no engine keeps running orphaned
        in the background. Unlike :meth:`ProcessHandle.stop` this blocks, for
        at most about ``grace_period`` seconds plus the time to kill.
        """
