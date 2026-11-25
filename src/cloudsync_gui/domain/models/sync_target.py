"""What is synchronized: a local folder, a remote folder and a direction."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.errors import DomainValidationError


class SyncDirection(StrEnum):
    """Which side's changes are propagated (FR-03)."""

    BIDIRECTIONAL = "bidirectional"
    DOWNLOAD_ONLY = "download_only"
    UPLOAD_ONLY = "upload_only"


@dataclass(frozen=True, slots=True, kw_only=True)
class SyncTarget:
    """A pair of folders kept in sync in a given direction.

    Only the shape of the paths is validated here. Whether the local folder
    exists or is mounted is checked by the infrastructure layer (FR-07).
    """

    local_path: Path
    remote_path: PurePosixPath
    direction: SyncDirection = SyncDirection.BIDIRECTIONAL

    def __post_init__(self) -> None:
        if not self.local_path.is_absolute():
            raise DomainValidationError(
                f"Local path must be absolute: {self.local_path}"
            )
        if not self.remote_path.is_absolute():
            raise DomainValidationError(
                f"Remote path must start with '/': {self.remote_path}"
            )


def paths_overlap(first: Path, second: Path) -> bool:
    """Whether one path is the other or lies inside it.

    Compares path components only; resolving symbolic links is up to the
    caller. ``/home/a/Drive`` and ``/home/a/Drive 2`` do not overlap.
    """
    return (
        first == second or first.is_relative_to(second) or second.is_relative_to(first)
    )
