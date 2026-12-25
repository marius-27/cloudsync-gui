"""Files changed on both sides, and the user's decisions about them (FR-08).

Before deciding, the two versions can be compared side by side (D38).
"""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QCoreApplication, Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import AccountProfile, ConflictChoice, SyncConflict
from cloudsync_gui.presentation.dialogs.compare_dialog import (
    Background,
    CompareDialog,
    ReadContent,
    Side,
)


@dataclass(frozen=True, slots=True)
class OpenConflict:
    """A conflict awaiting a decision, with the decisions possible for it."""

    profile: AccountProfile
    conflict: SyncConflict
    choices: tuple[ConflictChoice, ...]


def _place(path: PurePosixPath | None) -> str:
    if path is not None:
        return str(path)
    return QCoreApplication.translate("ConflictsDialog", "not known")


def _time(conflict: SyncConflict) -> str:
    moment = conflict.resolved_at or conflict.detected_at
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


class ConflictsDialog(QDialog):
    """Lists open conflicts and asks what to keep; shows resolved ones.

    Choosing emits :attr:`resolve_requested`; the caller carries it out
    and calls :meth:`show_conflicts` with the new lists.
    """

    resolve_requested = Signal(object, object, object)
    """(AccountProfile, SyncConflict, ConflictChoice)"""

    def __init__(
        self,
        open_conflicts: list[OpenConflict],
        history: list[tuple[AccountProfile, SyncConflict]],
        parent: QWidget | None = None,
        *,
        backup_folder: Path | None = None,
        read_content: ReadContent | None = None,
        background: Background | None = None,
    ) -> None:
        super().__init__(parent)
        self._read_content = read_content
        self._background = background
        self.setWindowTitle(self.tr("Conflicts"))
        self.setMinimumSize(720, 420)
        self._open: list[OpenConflict] = []

        explanation = QLabel(
            self.tr(
                "These files were changed both on this computer and online "
                "since they were last synchronized. Both versions were kept. "
                "Choose which to keep: the change is synchronized on the next "
                "run. Nothing is deleted; a version left out is moved to the "
                "backup folder{folder}."
            ).format(folder=f" ({backup_folder})" if backup_folder else "")
        )
        explanation.setWordWrap(True)

        self.open_list = QTreeWidget()
        self.open_list.setRootIsDecorated(False)
        self.open_list.setHeaderLabels(
            [
                self.tr("Account"),
                self.tr("File"),
                self.tr("This computer's version"),
                self.tr("Online version"),
                self.tr("Found"),
            ]
        )
        self.open_list.currentItemChanged.connect(self._update_buttons)
        if read_content is not None:
            self.open_list.itemDoubleClicked.connect(self.compare_selected)

        self.keep_local_button = QPushButton(self.tr("Keep This Computer's Version"))
        self.keep_online_button = QPushButton(self.tr("Keep Online Version"))
        self.keep_both_button = QPushButton(self.tr("Keep Both"))
        self._buttons = {
            ConflictChoice.KEEP_LOCAL: self.keep_local_button,
            ConflictChoice.KEEP_ONLINE: self.keep_online_button,
            ConflictChoice.KEEP_BOTH: self.keep_both_button,
        }
        self.compare_button = QPushButton(self.tr("Compare Versions…"))
        self.compare_button.setAutoDefault(False)
        self.compare_button.setVisible(read_content is not None)
        self.compare_button.clicked.connect(self.compare_selected)
        choice_row = QHBoxLayout()
        choice_row.addWidget(self.compare_button)
        choice_row.addStretch()
        for choice, button in self._buttons.items():
            button.setAutoDefault(False)
            button.clicked.connect(lambda _=False, c=choice: self._choose(c))
            choice_row.addWidget(button)

        open_page = QWidget()
        open_layout = QVBoxLayout(open_page)
        open_layout.addWidget(explanation)
        open_layout.addWidget(self.open_list, stretch=1)
        open_layout.addLayout(choice_row)

        self.history_list = QTreeWidget()
        self.history_list.setRootIsDecorated(False)
        self.history_list.setHeaderLabels(
            [
                self.tr("Account"),
                self.tr("File"),
                self.tr("Decision"),
                self.tr("Resolved"),
            ]
        )

        self.tabs = QTabWidget()
        self.tabs.addTab(open_page, self.tr("Open"))
        self.tabs.addTab(self.history_list, self.tr("History"))

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs, stretch=1)
        layout.addWidget(close)
        self.show_conflicts(open_conflicts, history)

    def show_conflicts(
        self,
        open_conflicts: list[OpenConflict],
        history: list[tuple[AccountProfile, SyncConflict]],
    ) -> None:
        self._open = list(open_conflicts)
        self.open_list.clear()
        for entry in self._open:
            conflict = entry.conflict
            QTreeWidgetItem(
                self.open_list,
                [
                    entry.profile.display_name,
                    str(conflict.path),
                    _place(conflict.local_copy),
                    _place(conflict.online_copy),
                    _time(conflict),
                ],
            )
        first = self.open_list.topLevelItem(0)
        if first is not None:
            self.open_list.setCurrentItem(first)
        self.tabs.setTabText(0, self.tr("Open ({count})").format(count=len(self._open)))

        decisions = {
            ConflictChoice.KEEP_LOCAL: self.tr("Kept this computer's version"),
            ConflictChoice.KEEP_ONLINE: self.tr("Kept the online version"),
            ConflictChoice.KEEP_BOTH: self.tr("Kept both"),
        }
        self.history_list.clear()
        for profile, conflict in history:
            assert conflict.choice is not None
            QTreeWidgetItem(
                self.history_list,
                [
                    profile.display_name,
                    str(conflict.path),
                    decisions[conflict.choice],
                    _time(conflict),
                ],
            )
        for tree in (self.open_list, self.history_list):
            for column in range(tree.columnCount()):
                tree.resizeColumnToContents(column)
        self._update_buttons()

    def selected(self) -> OpenConflict | None:
        item = self.open_list.currentItem()
        if item is None:
            return None
        index = self.open_list.indexOfTopLevelItem(item)
        return self._open[index] if 0 <= index < len(self._open) else None

    def versions(self, entry: OpenConflict) -> list[Side]:
        """The versions of ``entry`` that are known, this computer's first."""
        root = entry.profile.account.sync_target.local_path
        known = [
            (self.tr("This computer's version"), entry.conflict.local_copy),
            (self.tr("Online version"), entry.conflict.online_copy),
        ]
        return [
            Side(title, root.joinpath(*copy.parts))
            for title, copy in known
            if copy is not None
        ]

    def compare_selected(self) -> None:
        """Show the selected conflict's versions next to each other."""
        entry = self.selected()
        if self._read_content is None or entry is None:
            return
        sides = self.versions(entry)
        if not sides:
            return
        if self._background is None:
            viewer = CompareDialog(sides, self._read_content, self)
        else:
            viewer = CompareDialog(
                sides, self._read_content, self, background=self._background
            )
        viewer.exec()
        viewer.deleteLater()

    def _update_buttons(self) -> None:
        entry = self.selected()
        self.compare_button.setEnabled(entry is not None and bool(self.versions(entry)))
        self.compare_button.setToolTip(
            ""
            if entry is None or self.versions(entry)
            else self.tr("Where the versions are is not known.")
        )
        for choice, button in self._buttons.items():
            button.setEnabled(entry is not None and choice in entry.choices)

    def _choose(self, choice: ConflictChoice) -> None:
        entry = self.selected()
        if entry is not None and choice in entry.choices:
            self.resolve_requested.emit(entry.profile, entry.conflict, choice)
