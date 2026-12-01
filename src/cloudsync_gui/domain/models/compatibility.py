"""Items an engine cannot synchronize faithfully, found before a run (D31).

A compatibility check only reads: it lists what would be synchronized and
reports what the engine would skip or confuse. Unlike the warnings read
from a running engine, it covers every listed item, but only the kinds of
problem it knows how to look for.
"""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath

from cloudsync_gui.domain.errors import DomainValidationError


class CompatibilityProblem(StrEnum):
    UNEXPORTABLE_DOCUMENT = "unexportable_document"
    """A native Google document with no export in the account's formats."""
    DUPLICATE_NAME = "duplicate_name"
    """Several online items that would get the same local name."""
    INVALID_NAME = "invalid_name"
    """A local name the cloud service refuses; the item stays local only."""
    PATH_TOO_LONG = "path_too_long"
    """A local path longer than the cloud service accepts."""
    CASE_CONFLICT = "case_conflict"
    """Local names differing only in letter case, which the cloud service
    treats as the same; only one of them can be uploaded."""


@dataclass(frozen=True, slots=True)
class CompatibilityIssue:
    """One item, named relative to the account's synchronized folder.

    ``path`` is the name the item would have locally; ``detail`` adds what
    the user needs to find it (a document type, a number of items).
    """

    problem: CompatibilityProblem
    path: PurePosixPath
    detail: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.problem, CompatibilityProblem):
            raise DomainValidationError("Invalid compatibility problem")
        if (
            not isinstance(self.path, PurePosixPath)
            or self.path.is_absolute()
            or not self.path.parts
            or ".." in self.path.parts
        ):
            raise DomainValidationError("An issue needs a relative item path")


def _order(issue: CompatibilityIssue) -> tuple[str, str, str]:
    text = str(issue.path)
    return (text.casefold(), text, issue.problem.value)


@dataclass(frozen=True, slots=True)
class CompatibilityReport:
    """What a completed check found among ``checked_items`` listed items."""

    issues: tuple[CompatibilityIssue, ...]
    checked_items: int

    def __post_init__(self) -> None:
        if (
            isinstance(self.checked_items, bool)
            or not isinstance(self.checked_items, int)
            or self.checked_items < 0
        ):
            raise DomainValidationError("The number of checked items is invalid")
        object.__setattr__(self, "issues", tuple(sorted(self.issues, key=_order)))

    @property
    def is_clean(self) -> bool:
        return not self.issues

    def with_problem(
        self, problem: CompatibilityProblem
    ) -> tuple[CompatibilityIssue, ...]:
        return tuple(issue for issue in self.issues if issue.problem is problem)


@dataclass(frozen=True, slots=True)
class CompatibilityFailure:
    """Why the check could not be completed; nothing is known either way."""

    message: str
    sign_in_required: bool = False
