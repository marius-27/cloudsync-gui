"""Builds the exact rclone command lines used for Google Drive."""

from pathlib import Path, PurePosixPath

from cloudsync_gui.infrastructure.processes import ProcessSpec
from cloudsync_gui.infrastructure.providers.google_drive.config import REMOTE_NAME

FORBIDDEN_SUBCOMMANDS = frozenset(
    {
        "sync",
        "move",
        "moveto",
        "delete",
        "deletefile",
        "purge",
        "rmdir",
        "rmdirs",
        "dedupe",
        "cleanup",
    }
)
"""rclone commands this builder never produces.

``sync`` makes the destination match the source by deleting files,
``cleanup`` empties the Google Drive trash, ``dedupe`` deletes duplicates,
and the rest remove or move data directly.
"""

FORBIDDEN_OPTIONS = frozenset({"--resync", "--force", "--drive-use-trash=false"})
"""Options that skip bisync's safety checks or delete without the trash."""

GLOBAL_OPTIONS: tuple[str, ...] = ("--ask-password=false",)
"""Added to every command.

rclone asks for a password on the terminal if a configuration is encrypted;
from a GUI nobody would see the question and the process would wait forever.
"""


def remote_spec(remote_path: PurePosixPath) -> str:
    """``gdrive:/Documents`` style address of a folder on the account's drive.

    Raises:
        ValueError: The path is relative or tries to climb with ``..``.
    """
    if not remote_path.is_absolute() or ".." in remote_path.parts:
        raise ValueError(f"Remote path must be absolute, without '..': {remote_path}")
    return f"{REMOTE_NAME}:{remote_path}"


class GoogleDriveCommandBuilder:
    """Turns an intent into a ``ProcessSpec`` for one account's rclone config.

    Every command names the account's own ``--config`` file, so rclone never
    falls back to the user's ``~/.config/rclone/rclone.conf``.
    """

    def __init__(self, executable: Path) -> None:
        if not executable.is_absolute():
            raise ValueError(f"Executable path must be absolute: {executable}")
        self._executable = executable

    def about(self, config_file: Path) -> ProcessSpec:
        """Storage quota and usage, as JSON on standard output."""
        return self._spec(config_file, ["about", f"{REMOTE_NAME}:", "--json"])

    def list_folders(
        self, config_file: Path, remote_path: PurePosixPath
    ) -> ProcessSpec:
        """The folders directly inside ``remote_path``, as JSON.

        Used to let the user pick which Drive folder to synchronize. Only
        one level is read, and file times and types are skipped, to stay fast.
        """
        return self._spec(
            config_file,
            [
                "lsjson",
                remote_spec(remote_path),
                "--dirs-only",
                "--max-depth",
                "1",
                "--no-modtime",
                "--no-mimetype",
            ],
        )

    def _spec(self, config_file: Path, arguments: list[str]) -> ProcessSpec:
        if not config_file.is_absolute():
            raise ValueError(f"Configuration file must be absolute: {config_file}")
        all_arguments = ("--config", str(config_file), *GLOBAL_OPTIONS, *arguments)
        # A last line of defence: no code path here may ever emit these.
        if FORBIDDEN_SUBCOMMANDS.intersection(
            arguments
        ) or FORBIDDEN_OPTIONS.intersection(arguments):
            raise RuntimeError("Refusing to build a destructive rclone command")
        return ProcessSpec(program=self._executable, arguments=all_arguments)
