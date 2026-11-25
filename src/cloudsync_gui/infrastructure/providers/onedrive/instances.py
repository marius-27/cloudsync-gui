"""OneDrive clients already running, whoever started them.

Two clients working on the same configuration, or on overlapping folders,
can overwrite or delete each other's changes. The client's own guard
("The 'onedrive' application is already running") was not triggered by two
instances on one configuration directory in tests with v2.5.12, so the
application checks for itself before it starts one.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from cloudsync_gui.infrastructure.processes.inspection import (
    ProcessLister,
    list_processes,
)
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    CONFIG_FILE_NAME,
    parse_config,
)
from cloudsync_gui.infrastructure.providers.onedrive.detection import (
    ONEDRIVE_EXECUTABLE,
)

DEFAULT_SYNC_DIR = "~/OneDrive"
"""The client's sync_dir when its configuration does not set one."""


def default_config_dir() -> Path:
    """Where the client keeps its configuration without ``--confdir``."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / "onedrive"


@dataclass(frozen=True, slots=True)
class OneDriveInstance:
    pid: int
    config_dir: Path


type InstanceFinder = Callable[[], list[OneDriveInstance]]


def config_dir_of(arguments: tuple[str, ...]) -> Path:
    """The configuration directory a client was started with."""
    for index, argument in enumerate(arguments):
        if argument == "--confdir" and index + 1 < len(arguments):
            return Path(arguments[index + 1]).expanduser()
        if argument.startswith("--confdir="):
            return Path(argument.split("=", 1)[1]).expanduser()
    return default_config_dir()


def running_instances(lister: ProcessLister = list_processes) -> list[OneDriveInstance]:
    """Every running OneDrive client of the current user."""
    return [
        OneDriveInstance(process.pid, config_dir_of(process.arguments))
        for process in lister()
        if process.name == ONEDRIVE_EXECUTABLE
    ]


def sync_dir_of(config_dir: Path) -> Path:
    """The folder a client with this configuration synchronizes.

    Raises:
        OSError: The configuration exists but cannot be read.
    """
    config_file = config_dir / CONFIG_FILE_NAME
    values = parse_config(config_file.read_text()) if config_file.exists() else {}
    folder = Path(values.get("sync_dir") or DEFAULT_SYNC_DIR).expanduser()
    return folder if folder.is_absolute() else Path.home() / folder
