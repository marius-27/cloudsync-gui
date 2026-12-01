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
