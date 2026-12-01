"""A synchronization conflict and its eventual resolution (FR-08).

Providers may report a conflict without identifying both saved copies. A
missing copy therefore means unknown, not that the version was preserved or
lost. Paths name files relative to the account's synchronization root.
"""

from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from pathlib import PurePosixPath
from typing import Self

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.account import AccountId, is_safe_account_id


class ConflictChoice(StrEnum):
    """The user's decision, independently of a provider's engine options."""

    KEEP_LOCAL = "keep_local"
    KEEP_ONLINE = "keep_online"
    KEEP_BOTH = "keep_both"


def _check_path(name: str, path: PurePosixPath) -> None:
    if (
        not isinstance(path, PurePosixPath)
        or path.is_absolute()
        or not path.parts
        or ".." in path.parts
    ):
        raise DomainValidationError(f"{name} must be a non-empty relative file path")


def _check_time(name: str, value: datetime) -> None:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise DomainValidationError(f"{name} must be timezone-aware")


@dataclass(frozen=True, slots=True, kw_only=True)
class SyncConflict:
    """One reported conflict, awaiting a decision or already resolved.

    ``local_copy`` and ``online_copy`` are optional known locations of the
    versions, relative to their respective synchronization roots. Their
    presence records what was reported, not a guarantee of current access.
    """

    account_id: AccountId
    path: PurePosixPath
    detected_at: datetime
    local_copy: PurePosixPath | None = None
    online_copy: PurePosixPath | None = None
    choice: ConflictChoice | None = None
    resolved_at: datetime | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.account_id, str) or not is_safe_account_id(
            self.account_id
        ):
            raise DomainValidationError("Invalid conflict account id")
        _check_path("path", self.path)
        for name in ("local_copy", "online_copy"):
            copy = getattr(self, name)
            if copy is not None:
                _check_path(name, copy)
        _check_time("detected_at", self.detected_at)
        if (self.choice is None) != (self.resolved_at is None):
            raise DomainValidationError("A resolution needs both a choice and a time")
        if self.choice is not None and not isinstance(self.choice, ConflictChoice):
            raise DomainValidationError("Invalid conflict choice")
        if self.resolved_at is not None:
            _check_time("resolved_at", self.resolved_at)
            if self.resolved_at < self.detected_at:
                raise DomainValidationError("Resolution cannot predate detection")

    @property
    def is_resolved(self) -> bool:
        return self.choice is not None

    def resolved(self, choice: ConflictChoice, at: datetime) -> Self:
        """Return a record of a completed resolution; never resolve twice.

        This records a completed action. It does not itself change files.
        """
        if self.is_resolved:
            raise DomainValidationError("This conflict is already resolved")
        if not isinstance(choice, ConflictChoice):
            raise DomainValidationError("Invalid conflict choice")
        return replace(self, choice=choice, resolved_at=at)
