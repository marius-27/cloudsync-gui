"""A file's content, or two files side by side with their differences (D38).

Only reads: nothing here changes a file. Reading and comparing run in the
background, since files can be large. Text is compared line by line, with
changed, removed and added lines colored and marked; pictures are shown
next to each other; other files are compared as a whole, and can be opened
with the desktop's default application.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFontDatabase, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import ContentKind, FileContent
from cloudsync_gui.presentation.labels import data_size
from cloudsync_gui.presentation.text_differences import (
    Change,
    DiffRow,
    difference_starts,
    side_by_side,
)

type Background = Callable[[Callable[[], object], Callable[[object], None]], None]
"""``run(work, on_done)``: ``work()`` off the event loop, then
``on_done(result)`` on it."""

ReadContent = Callable[[Path], FileContent]
"""Read a file for showing; may raise OSError."""

OpenFile = Callable[[Path], bool]
"""Open a file with the desktop's default application; False on failure."""


@dataclass(frozen=True, slots=True)
class Side:
    """One file to show: a title for it, and where it is."""

    title: str
    path: Path


def _at_once(work: Callable[[], object], on_done: Callable[[object], None]) -> None:
    on_done(work())


def _open_with_default_application(path: Path) -> bool:
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


@dataclass(frozen=True, slots=True)
class _Loaded:
    contents: list[FileContent | OSError]
    rows: list[DiffRow] | None


_MARKS = {Change.SAME: "", Change.CHANGED: "≠", Change.REMOVED: "-", Change.ADDED: "+"}

_LIGHT = {
    Change.CHANGED: "#fff5b1",
    Change.REMOVED: "#ffebe9",
    Change.ADDED: "#e6ffec",
}
_DARK = {
    Change.CHANGED: "#3d3410",
    Change.REMOVED: "#4b1c1f",
    Change.ADDED: "#12361f",
}

# Columns of the side-by-side list.
LEFT_NUMBER, LEFT_TEXT, MARK, RIGHT_NUMBER, RIGHT_TEXT = range(5)


class CompareDialog(QDialog):
    """Shows one file's content, or compares two files.

    With one side, the file's content is shown. With two, the first is on
    the left and the second on the right.
    """

    def __init__(
        self,
        sides: list[Side],
        read_content: ReadContent,
        parent: QWidget | None = None,
        *,
        background: Background = _at_once,
        open_file: OpenFile = _open_with_default_application,
    ) -> None:
        if not 1 <= len(sides) <= 2:
            raise ValueError("One or two files are shown")
        super().__init__(parent)
        self._sides = list(sides)
        self._open_file = open_file
        self._starts: list[int] = []
        self._closed = False
        self.finished.connect(self._close)
        if len(sides) == 1:
            self.setWindowTitle(
                self.tr("Content of {name}").format(name=sides[0].path.name)
            )
        else:
            self.setWindowTitle(
                self.tr("Compare {name}").format(name=sides[0].path.name)
            )
        self.setMinimumSize(800, 500)

        self.summary = QLabel(self.tr("Reading…"))
        self.summary.setWordWrap(True)

        self.pages = QStackedWidget()
        self.text_view = QPlainTextEdit()
        self.text_view.setReadOnly(True)
        self.text_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.diff_list = QTreeWidget()
        self.diff_list.setRootIsDecorated(False)
        self.diff_list.setUniformRowHeights(True)
        self.diff_list.setAlternatingRowColors(False)
        self.diff_list.currentItemChanged.connect(self._update_jumps)
        self.diff_list.setHeaderLabels(["", sides[0].title, "", "", sides[-1].title])
        fixed = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        self.text_view.setFont(fixed)
        self.diff_list.setFont(fixed)
        self.pictures = QWidget()
        self._picture_row = QHBoxLayout(self.pictures)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.details.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        for page in (self.details, self.text_view, self.diff_list, self.pictures):
            self.pages.addWidget(page)

        self.previous_button = QPushButton(self.tr("Previous Difference"))
        self.next_button = QPushButton(self.tr("Next Difference"))
        self.previous_button.clicked.connect(lambda: self._jump(-1))
        self.next_button.clicked.connect(lambda: self._jump(1))
        self.open_buttons: list[QPushButton] = []
        action_row = QHBoxLayout()
        for side in self._sides:
            button = QPushButton(
                self.tr("Open {title}").format(title=side.title)
                if len(self._sides) == 2
                else self.tr("Open with Default Application")
            )
            button.clicked.connect(lambda _=False, s=side: self._open(s))
            self.open_buttons.append(button)
            action_row.addWidget(button)
        action_row.addStretch()
        action_row.addWidget(self.previous_button)
        action_row.addWidget(self.next_button)
        for button in (*self.open_buttons, self.previous_button, self.next_button):
            button.setAutoDefault(False)
        self.previous_button.setVisible(False)
        self.next_button.setVisible(False)

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.summary)
        layout.addWidget(self.pages, stretch=1)
        layout.addLayout(action_row)
        layout.addWidget(close)

        paths = [side.path for side in self._sides]

        def work() -> object:
            contents: list[FileContent | OSError] = []
            for path in paths:
                try:
                    contents.append(read_content(path))
                except OSError as error:
                    contents.append(error)
            rows = None
            if len(contents) == 2 and all(
                isinstance(c, FileContent) and c.kind is ContentKind.TEXT
                for c in contents
            ):
                left, right = contents
                assert isinstance(left, FileContent) and isinstance(right, FileContent)
                assert left.text is not None and right.text is not None
                rows = side_by_side(left.text, right.text)
            return _Loaded(contents, rows)

        background(work, self._show)

    def _close(self) -> None:
        self._closed = True

    def _show(self, result: object) -> None:
        if self._closed:
            return
        assert isinstance(result, _Loaded)
        problems = [
            (side, content)
            for side, content in zip(self._sides, result.contents, strict=True)
            if isinstance(content, OSError)
        ]
        if problems:
            self.summary.setText(
                "\n".join(
                    self.tr("{title} could not be read: {error}").format(
                        title=side.title, error=error.strerror or error
                    )
                    for side, error in problems
                )
            )
            self.details.setText("")
            self.pages.setCurrentWidget(self.details)
            return
        contents = [c for c in result.contents if isinstance(c, FileContent)]
        if len(contents) == 1:
            self._show_one(contents[0])
        elif result.rows is not None:
            self._show_rows(contents, result.rows)
        else:
            self._show_two(contents)

    def _show_one(self, content: FileContent) -> None:
        self.summary.setText(self._describe(content))
        if content.kind is ContentKind.TEXT:
            assert content.text is not None
            self.text_view.setPlainText(content.text)
            self.pages.setCurrentWidget(self.text_view)
        elif content.kind is ContentKind.IMAGE:
            self._show_pictures([content])
        else:
            self.details.setText(self._cannot_show(content))
            self.pages.setCurrentWidget(self.details)

    def _show_rows(self, contents: list[FileContent], rows: list[DiffRow]) -> None:
        self._starts = difference_starts(rows)
        if contents[0].same_as(contents[1]):
            self.summary.setText(self.tr("The files are identical."))
        elif not self._starts:
            # Same lines; only line endings or a final newline differ.
            self.summary.setText(
                self.tr("The lines are the same; only line endings differ.")
            )
        else:
            self.summary.setText(self.tr("%n difference(s).", "", len(self._starts)))
        colors = _DARK if self._dark() else _LIGHT
        tips = {
            Change.CHANGED: self.tr("Changed line"),
            Change.REMOVED: self.tr("Only in {title}").format(
                title=self._sides[0].title
            ),
            Change.ADDED: self.tr("Only in {title}").format(title=self._sides[1].title),
        }
        items: list[QTreeWidgetItem] = []
        for row in rows:
            item = QTreeWidgetItem(
                [
                    "" if row.left_number is None else str(row.left_number),
                    row.left,
                    _MARKS[row.change],
                    "" if row.right_number is None else str(row.right_number),
                    row.right,
                ]
            )
            if row.change is not Change.SAME:
                brush = QBrush(QColor(colors[row.change]))
                for column in range(5):
                    item.setBackground(column, brush)
                item.setToolTip(MARK, tips[row.change])
            for column in (LEFT_NUMBER, MARK, RIGHT_NUMBER):
                item.setTextAlignment(column, Qt.AlignmentFlag.AlignRight)
            items.append(item)
        self.diff_list.clear()
        self.diff_list.addTopLevelItems(items)
        for column in (LEFT_NUMBER, MARK, RIGHT_NUMBER):
            self.diff_list.resizeColumnToContents(column)
        width = max(200, (self.diff_list.viewport().width() - 120) // 2)
        self.diff_list.setColumnWidth(LEFT_TEXT, width)
        self.pages.setCurrentWidget(self.diff_list)
        self.previous_button.setVisible(True)
        self.next_button.setVisible(True)
        self._update_jumps()
        if self._starts:
            self._go_to(self._starts[0])

    def _show_two(self, contents: list[FileContent]) -> None:
        left, right = contents
        if left.same_as(right):
            verdict = self.tr("The files are identical.")
        else:
            verdict = self.tr("The files differ.")
        self.summary.setText(verdict)
        if left.kind is ContentKind.IMAGE and right.kind is ContentKind.IMAGE:
            self._show_pictures(contents)
            return
        self.details.setText(
            "\n\n".join(
                f"{side.title}\n{self._describe(content)}"
                for side, content in zip(self._sides, contents, strict=True)
            )
            + "\n\n"
            + self.tr(
                "Only text files are compared line by line. Open the files "
                "to look at them."
            )
        )
        self.pages.setCurrentWidget(self.details)

    def _show_pictures(self, contents: list[FileContent]) -> None:
        while (child := self._picture_row.takeAt(0)) is not None:
            if (widget := child.widget()) is not None:
                widget.deleteLater()
        for side, content in zip(self._sides, contents, strict=False):
            column = QVBoxLayout()
            if len(contents) == 2:
                column.addWidget(QLabel(side.title))
            picture = QLabel()
            picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pixmap = QPixmap(str(content.path))
            if pixmap.isNull():
                picture.setText(self.tr("The picture could not be drawn."))
            else:
                picture.setPixmap(pixmap)
                picture.setToolTip(
                    self.tr("{width} x {height} pixels").format(
                        width=pixmap.width(), height=pixmap.height()
                    )
                )
            scroll = QScrollArea()
            scroll.setWidget(picture)
            scroll.setWidgetResizable(True)
            column.addWidget(scroll, stretch=1)
            holder = QWidget()
            holder.setLayout(column)
            self._picture_row.addWidget(holder)
        self.pages.setCurrentWidget(self.pictures)

    def _describe(self, content: FileContent) -> str:
        kinds = {
            ContentKind.TEXT: self.tr("Text"),
            ContentKind.IMAGE: self.tr("Picture"),
            ContentKind.TOO_LARGE: self.tr("Too large to show"),
            ContentKind.OTHER: self.tr("Not text or a picture"),
        }
        return self.tr("{kind}, {size}: {path}").format(
            kind=kinds[content.kind], size=data_size(content.size), path=content.path
        )

    def _cannot_show(self, content: FileContent) -> str:
        if content.kind is ContentKind.TOO_LARGE:
            return self.tr(
                "This file is larger than the application shows as text. "
                "Open it with its application to look at it."
            )
        return self.tr(
            "This file is not text or a picture the application can show. "
            "Open it with its application to look at it."
        )

    def _dark(self) -> bool:
        return self.palette().base().color().lightnessF() < 0.5

    def current_difference(self) -> int | None:
        """The index (in the difference list) of the difference shown."""
        item = self.diff_list.currentItem()
        if item is None or not self._starts:
            return None
        row = self.diff_list.indexOfTopLevelItem(item)
        before = [i for i, start in enumerate(self._starts) if start <= row]
        return before[-1] if before else None

    def _jump(self, step: int) -> None:
        if not self._starts:
            return
        item = self.diff_list.currentItem()
        row = -1 if item is None else self.diff_list.indexOfTopLevelItem(item)
        if step > 0:
            later = [start for start in self._starts if start > row]
            target = later[0] if later else None
        else:
            current = self.current_difference()
            earlier = (
                self._starts[:current]
                if current is not None
                else [s for s in self._starts if s < row]
            )
            target = earlier[-1] if earlier else None
        if target is not None:
            self._go_to(target)

    def _go_to(self, row: int) -> None:
        item = self.diff_list.topLevelItem(row)
        if item is not None:
            self.diff_list.setCurrentItem(item)
            self.diff_list.scrollToItem(item, QTreeWidget.ScrollHint.PositionAtCenter)
        self._update_jumps()

    def _update_jumps(self) -> None:
        current = self.current_difference()
        count = len(self._starts)
        self.previous_button.setEnabled(current is not None and current > 0)
        self.next_button.setEnabled(
            count > 0 and (current is None or current < count - 1)
        )

    def _open(self, side: Side) -> None:
        if not self._open_file(side.path):
            QMessageBox.warning(
                self,
                self.tr("Open"),
                self.tr("No application could open {path}.").format(path=side.path),
            )
