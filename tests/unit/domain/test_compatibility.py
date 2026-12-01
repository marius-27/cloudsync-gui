"""The result of a compatibility check (D31)."""

from pathlib import PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
)

UNEXPORTABLE = CompatibilityProblem.UNEXPORTABLE_DOCUMENT
DUPLICATE = CompatibilityProblem.DUPLICATE_NAME


def issue(path: str, problem: CompatibilityProblem = DUPLICATE) -> CompatibilityIssue:
    return CompatibilityIssue(problem, PurePosixPath(path))


def test_issues_are_sorted_as_people_read_them() -> None:
    report = CompatibilityReport((issue("b"), issue("A/x"), issue("a")), 9)
    assert [str(i.path) for i in report.issues] == ["a", "A/x", "b"]
    assert report.checked_items == 9
    assert not report.is_clean


def test_issues_by_problem() -> None:
    report = CompatibilityReport((issue("Form", UNEXPORTABLE), issue("x.txt")), 2)
    assert report.with_problem(UNEXPORTABLE) == (issue("Form", UNEXPORTABLE),)
    assert report.with_problem(DUPLICATE) == (issue("x.txt"),)


def test_an_empty_report_is_clean() -> None:
    assert CompatibilityReport((), 0).is_clean


@pytest.mark.parametrize("path", ["", "/abs", "../up", "a/../b"])
def test_issue_paths_stay_inside_the_folder(path: str) -> None:
    with pytest.raises(DomainValidationError):
        issue(path)


def test_issue_needs_a_known_problem() -> None:
    with pytest.raises(DomainValidationError):
        CompatibilityIssue("duplicate_name", PurePosixPath("x"))  # type: ignore[arg-type]


@pytest.mark.parametrize("count", [-1, True, 1.5])
def test_checked_items_is_a_count(count: object) -> None:
    with pytest.raises(DomainValidationError):
        CompatibilityReport((), count)  # type: ignore[arg-type]
