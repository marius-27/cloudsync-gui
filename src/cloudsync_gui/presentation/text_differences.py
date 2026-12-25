"""Two texts side by side, line against line, as the compare window shows them.

Lines are matched with :mod:`difflib`. A block of lines replaced by
another is paired line by line as changed; what is left over on the longer
side is shown as removed (left) or added (right) against an empty line.
"""

from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import StrEnum


class Change(StrEnum):
    SAME = "same"
    CHANGED = "changed"
    REMOVED = "removed"
    """Only on the left: not in the right text."""
    ADDED = "added"
    """Only on the right: not in the left text."""


@dataclass(frozen=True, slots=True)
class DiffRow:
    """One row: a line of each text (or none), and how they differ."""

    change: Change
    left_number: int | None
    left: str
    right_number: int | None
    right: str


_PRECISE_BLOCK = 1000
"""A replaced block up to this many lines a side is matched again closely."""


def side_by_side(left: str, right: str) -> list[DiffRow]:
    """The rows showing ``left`` and ``right`` next to each other."""
    left_lines, right_lines = left.splitlines(), right.splitlines()
    rows: list[DiffRow] = []
    _match(left_lines, 0, len(left_lines), right_lines, 0, len(right_lines), rows)
    return rows


def _match(
    left: list[str],
    left_from: int,
    left_to: int,
    right: list[str],
    right_from: int,
    right_to: int,
    rows: list[DiffRow],
    *,
    precise: bool = False,
) -> None:
    # difflib's default treats very common lines (blank ones, braces) as
    # junk, which keeps large texts fast. A replaced block small enough is
    # then matched again without that, so common lines still line up.
    matcher = SequenceMatcher(
        None, left[left_from:left_to], right[right_from:right_to], autojunk=not precise
    )
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        i1, i2, j1, j2 = (
            i1 + left_from,
            i2 + left_from,
            j1 + right_from,
            j2 + right_from,
        )
        if tag == "equal":
            rows.extend(
                DiffRow(Change.SAME, i + 1, left[i], j + 1, right[j])
                for i, j in zip(range(i1, i2), range(j1, j2), strict=True)
            )
        elif (
            not precise and tag == "replace" and max(i2 - i1, j2 - j1) <= _PRECISE_BLOCK
        ):
            _match(left, i1, i2, right, j1, j2, rows, precise=True)
        else:
            _pair(left, i1, i2, right, j1, j2, rows)


def _pair(
    left: list[str],
    left_from: int,
    left_to: int,
    right: list[str],
    right_from: int,
    right_to: int,
    rows: list[DiffRow],
) -> None:
    paired = min(left_to - left_from, right_to - right_from)
    for offset in range(paired):
        i, j = left_from + offset, right_from + offset
        change = Change.SAME if left[i] == right[j] else Change.CHANGED
        rows.append(DiffRow(change, i + 1, left[i], j + 1, right[j]))
    rows.extend(
        DiffRow(Change.REMOVED, i + 1, left[i], None, "")
        for i in range(left_from + paired, left_to)
    )
    rows.extend(
        DiffRow(Change.ADDED, None, "", j + 1, right[j])
        for j in range(right_from + paired, right_to)
    )


def difference_starts(rows: list[DiffRow]) -> list[int]:
    """Where each run of differing rows begins, as row indexes."""
    return [
        index
        for index, row in enumerate(rows)
        if row.change is not Change.SAME
        and (index == 0 or rows[index - 1].change is Change.SAME)
    ]
