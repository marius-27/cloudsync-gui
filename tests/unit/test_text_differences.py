"""Two texts side by side, line against line (D38)."""

from cloudsync_gui.presentation.text_differences import (
    Change,
    DiffRow,
    difference_starts,
    side_by_side,
)

SAME, CHANGED, REMOVED, ADDED = (
    Change.SAME,
    Change.CHANGED,
    Change.REMOVED,
    Change.ADDED,
)


def test_identical_texts_are_all_same() -> None:
    assert side_by_side("a\nb\n", "a\nb") == [
        DiffRow(SAME, 1, "a", 1, "a"),
        DiffRow(SAME, 2, "b", 2, "b"),
    ]


def test_changed_removed_and_added_lines() -> None:
    rows = side_by_side("a\nb\nc\nd", "a\nB\nc\ne\nf")
    assert rows == [
        DiffRow(SAME, 1, "a", 1, "a"),
        DiffRow(CHANGED, 2, "b", 2, "B"),
        DiffRow(SAME, 3, "c", 3, "c"),
        DiffRow(CHANGED, 4, "d", 4, "e"),
        DiffRow(ADDED, None, "", 5, "f"),
    ]
    assert difference_starts(rows) == [1, 3]


def test_lines_only_on_the_left() -> None:
    rows = side_by_side("a\nx\ny\nb", "a\nb")
    assert [row.change for row in rows] == [SAME, REMOVED, REMOVED, SAME]
    assert rows[1] == DiffRow(REMOVED, 2, "x", None, "")
    assert difference_starts(rows) == [1]


def test_empty_texts() -> None:
    assert side_by_side("", "") == []
    assert side_by_side("", "a") == [DiffRow(ADDED, None, "", 1, "a")]
    assert difference_starts(side_by_side("a", "")) == [0]


def test_common_lines_still_line_up_in_large_texts() -> None:
    # Blank lines are so common here that difflib alone treats them as junk.
    left = "\n".join(["", "x", "}"] * 400)
    right = "\n".join(["", "x", "}"] * 200 + ["", "y", "}"] + ["", "x", "}"] * 199)
    rows = side_by_side(left, right)
    assert len(rows) == 1200
    assert [row for row in rows if row.change is not SAME] == [
        DiffRow(CHANGED, 602, "x", 602, "y")
    ]


def test_identical_lines_in_a_long_block_are_not_marked() -> None:
    left = "\n".join(["a"] * 1500 + ["b"])
    right = "\n".join(["c"] + ["a"] * 1500)
    rows = side_by_side(left, right)
    changed = [row for row in rows if row.change is not SAME]
    assert len(changed) < 5


def test_blank_lines_line_up_after_an_inserted_line() -> None:
    # Over 200 lines, difflib alone treats the many blank lines as junk and
    # would pair every line one place off.
    left = "\n".join(line for i in range(150) for line in ("", f"a{i}"))
    right = "\n".join(["new"] + [line for i in range(150) for line in ("", f"b{i}")])
    rows = side_by_side(left, right)
    assert rows[1] == DiffRow(SAME, 1, "", 2, "")
    assert sum(row.change is not SAME for row in rows) == 151
