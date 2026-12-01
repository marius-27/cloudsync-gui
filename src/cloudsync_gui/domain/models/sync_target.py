"""What is synchronized: a local folder, a remote folder and a direction."""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.conflict_policy import (
    DEFAULT_CONFLICT_POLICY,
    ConflictPolicy,
)
from cloudsync_gui.domain.models.google_export import (
    DEFAULT_GOOGLE_EXPORT_FORMAT,
    GoogleExportFormat,
)
from cloudsync_gui.domain.models.provider import (
    DEFAULT_SYNC_INTERVAL,
    MAXIMUM_SYNC_INTERVAL,
)
from cloudsync_gui.domain.models.selection import SelectiveSync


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
    interval_seconds: int = DEFAULT_SYNC_INTERVAL
    """How often the cloud is checked for changes. Local changes are sent as
    soon as they are noticed, where the engine can watch the folder."""
    deletion_limit: int | None = None
    """Above how many deletions a run stops before deleting anything; its
    unit depends on the service (see :func:`deletion_limit_range`). None:
    the service's default."""
    mount_point: Path | None = None
    """Where the filesystem holding the folder was mounted when the account
    was added (e.g. ``/run/media/u/USB``). If the folder is no longer on it,
    that drive is not mounted and nothing may run. None: not recorded
    (accounts added before this was kept)."""
    selection: SelectiveSync = field(default_factory=SelectiveSync)
    """Which folders inside the two folders are synchronized (D26);
    everything by default."""

    google_export_format: GoogleExportFormat = DEFAULT_GOOGLE_EXPORT_FORMAT
    """Preferred format for Google native documents; Office by default."""
    conflict_policy: ConflictPolicy = DEFAULT_CONFLICT_POLICY
    """How the engine settles a conflict by itself, where it can (D33)."""

    def __post_init__(self) -> None:
        if not isinstance(self.google_export_format, GoogleExportFormat):
            raise DomainValidationError("Invalid Google document export format")
        if not isinstance(self.conflict_policy, ConflictPolicy):
            raise DomainValidationError("Invalid conflict policy")
        if not self.local_path.is_absolute():
            raise DomainValidationError(
                f"Local path must be absolute: {self.local_path}"
            )
        if self.mount_point is not None and not self.mount_point.is_absolute():
            raise DomainValidationError(
                f"Mount point must be absolute: {self.mount_point}"
            )
        if not self.remote_path.is_absolute():
            raise DomainValidationError(
                f"Remote path must start with '/': {self.remote_path}"
            )
        if (
            isinstance(self.interval_seconds, bool)
            or not isinstance(self.interval_seconds, int)
            or not 1 <= self.interval_seconds <= MAXIMUM_SYNC_INTERVAL
        ):
            raise DomainValidationError(
                "The interval must be a whole number of seconds, at most one day"
            )


def paths_overlap(first: Path, second: Path) -> bool:
    """Whether one path is the other or lies inside it.

    Compares path components only; resolving symbolic links is up to the
    caller. ``/home/a/Drive`` and ``/home/a/Drive 2`` do not overlap.
    """
    return (
        first == second or first.is_relative_to(second) or second.is_relative_to(first)
    )
