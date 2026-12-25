"""A file's content, or two files compared side by side (D38)."""

from collections.abc import Callable
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QLabel, QMessageBox
from pytestqt.qtbot import QtBot

from cloudsync_gui.infrastructure.file_reading import read_content
from cloudsync_gui.presentation.dialogs import CompareDialog, Side
from cloudsync_gui.presentation.dialogs.compare_dialog import (
    LEFT_NUMBER,
    LEFT_TEXT,
    MARK,
    RIGHT_NUMBER,
    RIGHT_TEXT,
)


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


def picture(path: Path, color: str) -> Path:
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))
    return path


def compare(qtbot: QtBot, *paths: Path, **options: object) -> CompareDialog:
    titles = ["Kept copy", "Current file"]
    sides = [Side(title, path) for title, path in zip(titles, paths, strict=False)]
    dialog = CompareDialog(sides, read_content, **options)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    return dialog


def row(dialog: CompareDialog, index: int) -> list[str]:
    item = dialog.diff_list.topLevelItem(index)
    assert item is not None
    columns = (LEFT_NUMBER, LEFT_TEXT, MARK, RIGHT_NUMBER, RIGHT_TEXT)
    return [item.text(column) for column in columns]


def test_one_text_file_is_shown(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = compare(qtbot, write(tmp_path / "plan.txt", "Plan\nCină la 8\n"))
    assert dialog.windowTitle() == "Content of plan.txt"
    assert dialog.pages.currentWidget() is dialog.text_view
    assert dialog.text_view.toPlainText() == "Plan\nCină la 8\n"
    assert dialog.text_view.isReadOnly()
    assert dialog.summary.text().startswith("Text, ")
    assert str(tmp_path / "plan.txt") in dialog.summary.text()
    assert dialog.next_button.isHidden()
    assert [b.text() for b in dialog.open_buttons] == ["Open with Default Application"]


def test_two_text_files_side_by_side(qtbot: QtBot, tmp_path: Path) -> None:
    left = write(tmp_path / "old.txt", "a\nb\nc\nd\n")
    right = write(tmp_path / "new.txt", "a\nB\nc\ne\nf\n")
    dialog = compare(qtbot, left, right)

    assert dialog.windowTitle() == "Compare old.txt"
    assert dialog.pages.currentWidget() is dialog.diff_list
    assert dialog.summary.text() == "2 difference(s)."
    assert dialog.diff_list.topLevelItemCount() == 5
    assert row(dialog, 0) == ["1", "a", "", "1", "a"]
    assert row(dialog, 1) == ["2", "b", "≠", "2", "B"]
    assert row(dialog, 4) == ["", "", "+", "5", "f"]
    header = dialog.diff_list.headerItem()
    assert header.text(LEFT_TEXT) == "Kept copy"
    assert header.text(RIGHT_TEXT) == "Current file"
    changed = dialog.diff_list.topLevelItem(1)
    same = dialog.diff_list.topLevelItem(0)
    assert changed is not None and same is not None
    assert changed.background(LEFT_TEXT).color() != same.background(LEFT_TEXT).color()
    assert changed.toolTip(MARK) == "Changed line"
    added = dialog.diff_list.topLevelItem(4)
    assert added is not None
    assert added.toolTip(MARK) == "Only in Current file"
    assert [b.text() for b in dialog.open_buttons] == [
        "Open Kept copy",
        "Open Current file",
    ]


def test_next_and_previous_difference(qtbot: QtBot, tmp_path: Path) -> None:
    left = write(tmp_path / "old.txt", "a\nb\nc\nd\ne\nf\ng\n")
    right = write(tmp_path / "new.txt", "a\nB\nc\nd\nE\nf\nG\n")
    dialog = compare(qtbot, left, right)
    assert dialog.summary.text() == "3 difference(s)."
    assert dialog.current_difference() == 0
    assert not dialog.previous_button.isEnabled()
    assert dialog.next_button.isEnabled()

    dialog.next_button.click()
    assert dialog.current_difference() == 1
    current = dialog.diff_list.currentItem()
    assert current is not None
    assert current.text(LEFT_TEXT) == "e"
    dialog.next_button.click()
    assert dialog.current_difference() == 2
    assert not dialog.next_button.isEnabled()
    dialog.next_button.click()
    assert dialog.current_difference() == 2

    dialog.previous_button.click()
    assert dialog.current_difference() == 1
    dialog.previous_button.click()
    assert dialog.current_difference() == 0
    assert not dialog.previous_button.isEnabled()


def test_identical_files(qtbot: QtBot, tmp_path: Path) -> None:
    left = write(tmp_path / "a.txt", "same\n")
    right = write(tmp_path / "b.txt", "same\n")
    dialog = compare(qtbot, left, right)
    assert dialog.summary.text() == "The files are identical."
    assert not dialog.next_button.isEnabled()
    assert dialog.current_difference() is None


def test_only_line_endings_differ(qtbot: QtBot, tmp_path: Path) -> None:
    left = tmp_path / "a.txt"
    left.write_bytes(b"one\r\ntwo\r\n")
    right = write(tmp_path / "b.txt", "one\ntwo\n")
    dialog = compare(qtbot, left, right)
    assert dialog.summary.text() == "The lines are the same; only line endings differ."


def test_two_pictures_next_to_each_other(qtbot: QtBot, tmp_path: Path) -> None:
    left = picture(tmp_path / "a.png", "red")
    right = picture(tmp_path / "b.png", "blue")
    dialog = compare(qtbot, left, right)
    assert dialog.pages.currentWidget() is dialog.pictures
    assert dialog.summary.text() == "The files differ."
    pictures = [
        label
        for label in dialog.pictures.findChildren(QLabel)
        if label.pixmap() and not label.pixmap().isNull()
    ]
    assert len(pictures) == 2
    assert pictures[0].toolTip() == "4 x 4 pixels"


def test_one_picture(qtbot: QtBot, tmp_path: Path) -> None:
    dialog = compare(qtbot, picture(tmp_path / "a.png", "red"))
    assert dialog.pages.currentWidget() is dialog.pictures
    assert dialog.summary.text().startswith("Picture, ")


def test_other_files_are_compared_whole(qtbot: QtBot, tmp_path: Path) -> None:
    left = tmp_path / "a.zip"
    left.write_bytes(b"PK\x03\x04\x00same")
    right = tmp_path / "b.zip"
    right.write_bytes(b"PK\x03\x04\x00same")
    dialog = compare(qtbot, left, right)
    assert dialog.summary.text() == "The files are identical."
    assert dialog.pages.currentWidget() is dialog.details
    assert "Kept copy\nNot text or a picture" in dialog.details.text()
    assert "Only text files are compared line by line" in dialog.details.text()


def test_a_file_too_large_to_show(qtbot: QtBot, tmp_path: Path) -> None:
    big = write(tmp_path / "big.log", "x\n" * 10)

    def small_limit(path: Path) -> object:
        return read_content(path, text_limit=5)

    dialog = CompareDialog([Side("File", big)], small_limit)  # type: ignore[arg-type]
    qtbot.addWidget(dialog)
    assert dialog.summary.text().startswith("Too large to show, ")
    assert "larger than the application shows as text" in dialog.details.text()


def test_a_file_that_cannot_be_read(qtbot: QtBot, tmp_path: Path) -> None:
    present = write(tmp_path / "a.txt", "a")
    dialog = compare(qtbot, tmp_path / "gone.txt", present)
    assert dialog.summary.text().startswith("Kept copy could not be read: ")
    assert dialog.pages.currentWidget() is dialog.details


def test_reading_happens_in_the_background(qtbot: QtBot, tmp_path: Path) -> None:
    waiting: list[tuple[Callable[[], object], Callable[[object], None]]] = []
    dialog = compare(
        qtbot,
        write(tmp_path / "a.txt", "a"),
        background=lambda work, done: waiting.append((work, done)),
    )
    assert dialog.summary.text() == "Reading…"
    work, done = waiting.pop()
    done(work())
    assert dialog.text_view.toPlainText() == "a"


def test_a_result_after_closing_is_ignored(qtbot: QtBot, tmp_path: Path) -> None:
    waiting: list[tuple[Callable[[], object], Callable[[object], None]]] = []
    dialog = compare(
        qtbot,
        write(tmp_path / "a.txt", "a"),
        background=lambda work, done: waiting.append((work, done)),
    )
    dialog.reject()
    work, done = waiting.pop()
    done(work())
    assert dialog.text_view.toPlainText() == ""


def test_open_with_the_default_application(
    qtbot: QtBot, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened: list[Path] = []
    warnings: list[str] = []
    monkeypatch.setattr(
        QMessageBox, "warning", lambda _p, _t, text, *_: warnings.append(text)
    )
    answers = iter([True, False])

    def open_file(path: Path) -> bool:
        opened.append(path)
        return next(answers)

    left, right = write(tmp_path / "a.txt", "a"), write(tmp_path / "b.txt", "b")
    dialog = compare(qtbot, left, right, open_file=open_file)
    dialog.open_buttons[0].click()
    dialog.open_buttons[1].click()
    assert opened == [left, right]
    assert warnings == [f"No application could open {right}."]


def test_one_or_two_files(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="One or two"):
        CompareDialog([], read_content)
