"""What a synchronization would do, found by a dry run (FR-07).

Before a risky run (such as the first two-way synchronization, which
merges both sides) the engine is run with ``--dry-run``: it reports every
action without carrying it out. The user sees the totals before agreeing.
"""

from collections import Counter
from dataclasses import dataclass, field
from enum import StrEnum

MAX_EXAMPLES = 8
"""Paths kept per action, to show what kind of files are concerned."""


class PreviewAction(StrEnum):
    UPLOAD = "upload"
    DOWNLOAD = "download"
    DELETE_LOCAL = "delete_local"
    DELETE_ONLINE = "delete_online"
    REPLACE_LOCAL = "replace_local"
    """A local file replaced by the online version (kept in a backup)."""


@dataclass(frozen=True, slots=True)
class SyncPreview:
    """The totals of a dry run, with a few example paths per action."""

    counts: dict[PreviewAction, int] = field(default_factory=dict)
    examples: dict[PreviewAction, tuple[str, ...]] = field(default_factory=dict)

    def count(self, action: PreviewAction) -> int:
        return self.counts.get(action, 0)

    @property
    def deletions(self) -> int:
        return self.count(PreviewAction.DELETE_LOCAL) + self.count(
            PreviewAction.DELETE_ONLINE
        )

    @property
    def is_empty(self) -> bool:
        return not any(self.counts.values())


class PreviewTally:
    """Collects the actions a dry run reports, line by line."""

    def __init__(self) -> None:
        self._counts: Counter[PreviewAction] = Counter()
        self._examples: dict[PreviewAction, list[str]] = {}

    def add(self, action: PreviewAction, path: str) -> None:
        self._counts[action] += 1
        examples = self._examples.setdefault(action, [])
        if len(examples) < MAX_EXAMPLES:
            examples.append(path)

    def result(self) -> SyncPreview:
        return SyncPreview(
            counts=dict(self._counts),
            examples={action: tuple(paths) for action, paths in self._examples.items()},
        )


@dataclass(frozen=True, slots=True)
class PreviewFailure:
    """Why the dry run gave no answer."""

    message: str
    sign_in_required: bool = False
    """Only signing in again lets a run (and its dry run) go on."""
    offline: bool = False
    """The service could not be reached; trying again later may work."""
