"""How much space a cloud account has and uses (FR-05)."""

from dataclasses import dataclass

from cloudsync_gui.domain.errors import DomainValidationError


@dataclass(frozen=True, slots=True, kw_only=True)
class StorageUsage:
    """Space figures in bytes, as reported by the service.

    Services do not all report every figure, and an unlimited quota has no
    total, so every field may be None. The interface shows only what is known.
    """

    total: int | None = None
    used: int | None = None
    free: int | None = None
    trashed: int | None = None
    other: int | None = None
    """Space used by other services sharing the quota, e.g. Gmail and Photos."""

    def __post_init__(self) -> None:
        for name in ("total", "used", "free", "trashed", "other"):
            value = getattr(self, name)
            if value is not None and value < 0:
                raise DomainValidationError(f"{name} must not be negative")

    @property
    def used_fraction(self) -> float | None:
        """Share of the total quota in use, from 0.0 to 1.0, if both are known."""
        if self.total is None or self.used is None or self.total == 0:
            return None
        return min(1.0, self.used / self.total)


@dataclass(frozen=True, slots=True)
class StorageResult:
    """The outcome of asking a service for an account's storage usage."""

    usage: StorageUsage | None
    error: str | None = None
    sign_in_required: bool = False
    """The account's sign-in is missing, expired or revoked."""


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalUsage:
    """What an account's local folder takes, and what its disk has left."""

    used: int
    """Bytes in the folder's files (links are not followed)."""
    files: int
    free: int
    """Bytes the user can still write on the folder's file system."""
    total: int

    def __post_init__(self) -> None:
        for name in ("used", "files", "free", "total"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise DomainValidationError(f"{name} must be a size")


@dataclass(frozen=True, slots=True)
class AccountStorage:
    """What is known about an account's space, here and in the cloud."""

    local: LocalUsage | None = None
    local_error: str | None = None
    cloud: StorageResult | None = None
    """None: not asked yet, or the service cannot say."""
