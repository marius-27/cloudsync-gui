"""What one synchronization run changed (FR-05, stage 16)."""

from dataclasses import dataclass

from cloudsync_gui.domain.errors import DomainValidationError


@dataclass(frozen=True, slots=True)
class TransferSummary:
    """Files a run carried each way, and what it deleted.

    Counted from the engine's own messages, for the files it reported as
    done. ``bytes_transferred`` is None when the engine does not report it
    (the OneDrive client); rclone reports one total for both directions.
    """

    uploaded: int = 0
    downloaded: int = 0
    deleted_locally: int = 0
    deleted_online: int = 0
    bytes_transferred: int | None = None

    def __post_init__(self) -> None:
        for name in ("uploaded", "downloaded", "deleted_locally", "deleted_online"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise DomainValidationError(f"{name} must be a count")
        size = self.bytes_transferred
        if size is not None and (
            isinstance(size, bool) or not isinstance(size, int) or size < 0
        ):
            raise DomainValidationError("bytes_transferred must be a size")

    @property
    def is_empty(self) -> bool:
        """Nothing was carried or deleted."""
        return not (
            self.uploaded
            or self.downloaded
            or self.deleted_locally
            or self.deleted_online
        )


@dataclass(frozen=True, slots=True)
class TransferProgress:
    """How far a running transfer is, as far as its engine says.

    Every part is optional: rclone reports sizes, speed and time left, the
    OneDrive client only the files it has finished.
    """

    files_done: int | None = None
    files_total: int | None = None
    bytes_done: int | None = None
    bytes_total: int | None = None
    bytes_per_second: int | None = None
    seconds_left: int | None = None

    @property
    def percent(self) -> int | None:
        """0-100 by size if known, else by files; None: no end is known."""
        if self.bytes_total and self.bytes_done is not None:
            return min(100, self.bytes_done * 100 // self.bytes_total)
        if self.files_total and self.files_done is not None:
            return min(100, self.files_done * 100 // self.files_total)
        return None
