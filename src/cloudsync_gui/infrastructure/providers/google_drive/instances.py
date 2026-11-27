"""Finds rclone processes that are already transferring an account's files."""

from pathlib import Path

from cloudsync_gui.infrastructure.processes.inspection import RunningProcess

RCLONE_NAME = "rclone"

TRANSFER_SUBCOMMANDS = frozenset({"copy", "copyto", "sync", "bisync", "move", "moveto"})
"""Commands that change files. Short read-only ones such as ``about`` (the
storage usage this application asks for) may run alongside a transfer."""


def config_file_of(arguments: tuple[str, ...]) -> Path | None:
    """The ``--config`` file named on an rclone command line, if any."""
    for index, argument in enumerate(arguments):
        if argument == "--config" and index + 1 < len(arguments):
            return Path(arguments[index + 1])
        if argument.startswith("--config="):
            return Path(argument.removeprefix("--config="))
    return None


def transfers_using(
    config_file: Path, processes: list[RunningProcess]
) -> list[RunningProcess]:
    """The rclone transfers among ``processes`` that use ``config_file``.

    Each account has its own configuration file, so such a process works on
    this account: for example one left running after the application was
    stopped abruptly, since engines outlive their parent.
    """
    own = config_file.resolve()
    found: list[RunningProcess] = []
    for process in processes:
        arguments = process.arguments
        if process.name != RCLONE_NAME and not (
            arguments and Path(arguments[0]).name == RCLONE_NAME
        ):
            continue
        if not TRANSFER_SUBCOMMANDS.intersection(arguments[1:]):
            continue
        config = config_file_of(arguments)
        if config is not None and config.resolve() == own:
            found.append(process)
    return found
