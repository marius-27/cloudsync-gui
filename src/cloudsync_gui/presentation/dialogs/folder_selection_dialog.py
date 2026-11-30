"""Choosing which cloud folders of an account are synchronized (D26, D27)."""

from collections.abc import Callable
from html import escape
from pathlib import PurePosixPath

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QRadioButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountProfile,
    FolderListing,
    FolderListingFailure,
    FolderState,
    SelectionMode,
    SelectiveSync,
)
from cloudsync_gui.presentation.selection_ticks import (
    Tick,
    TickNode,
    UnresolvedFolderError,
    selection_from_ticks,
)

type ListFolders = Callable[
    [PurePosixPath | None, Callable[[FolderListing | FolderListingFailure], None]],
    Callable[[], None],
]
"""Lists the folders inside a folder (None: the root); returns a cancel."""

_PATH_ROLE = Qt.ItemDataRole.UserRole
_LOADED_ROLE = Qt.ItemDataRole.UserRole + 1

_TICKS = {
    Tick.TICKED: Qt.CheckState.Checked,
    Tick.UNTICKED: Qt.CheckState.Unchecked,
    Tick.PARTIAL: Qt.CheckState.PartiallyChecked,
}
_STATES = {
    FolderState.SELECTED: Qt.CheckState.Checked,
    FolderState.EXCLUDED: Qt.CheckState.Unchecked,
    FolderState.PARTIAL: Qt.CheckState.PartiallyChecked,
}


class FolderSelectionDialog(QDialog):
    """A tree of the account's folders with tick boxes.

    ``list_folders`` may list the cloud, this computer, or both together
    (see :meth:`FolderBrowsing.list_both`): each folder says where it is
    missing.

    Folders are listed one level at a time, when opened. Folders the
    current selection names but the listing lacks (removed online, or not
    known to the engine) are still shown, so they are never dropped
    silently. Nothing is changed here: the caller saves :attr:`selection`.
    """

    def __init__(
        self,
        profile: AccountProfile,
        list_folders: ListFolders,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._earlier = profile.account.sync_target.selection
        self._list_folders = list_folders
        self._cancels: dict[PurePosixPath | None, Callable[[], None]] = {}
        self._selection: SelectiveSync | None = None

        self.setWindowTitle(self.tr("Choose Folders"))
        self.setMinimumSize(520, 480)
        self.explanation = QLabel(
            self.tr(
                "<p>Choose which folders of <b>{name}</b> are synchronized. "
                "Folders left out are no longer synchronized; their copies on "
                "this computer are kept.</p>"
            ).format(name=escape(profile.display_name))
        )
        self.explanation.setWordWrap(True)
        self.everything_button = QRadioButton(
            self.tr("Everything except the unticked folders (new folders too)")
        )
        self.only_button = QRadioButton(
            self.tr("Only the ticked folders (new folders are left out)")
        )
        only = self._earlier.mode is SelectionMode.ONLY
        self.only_button.setChecked(only)
        self.everything_button.setChecked(not only)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemExpanded.connect(self._expanded)
        self.status = QLabel(self.tr("Listing folders…"))
        self.status.setWordWrap(True)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self.ok_button = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.ok_button.setEnabled(False)
        self._buttons.accepted.connect(self._accept_if_valid)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.explanation)
        layout.addWidget(self.everything_button)
        layout.addWidget(self.only_button)
        layout.addWidget(self.tree)
        layout.addWidget(self.status)
        layout.addWidget(self._buttons)

        self._request(None)

    @property
    def selection(self) -> SelectiveSync | None:
        """The chosen selection, once the dialog was accepted."""
        return self._selection

    # -- listing ------------------------------------------------------------

    def _request(self, folder: PurePosixPath | None) -> None:
        answered = False

        def done(result: FolderListing | FolderListingFailure) -> None:
            nonlocal answered
            answered = True
            self._cancels.pop(folder, None)
            self._show(folder, result)

        cancel = self._list_folders(folder, done)
        if not answered:  # some engines answer before returning
            self._cancels[folder] = cancel

    def _show(
        self, folder: PurePosixPath | None, result: FolderListing | FolderListingFailure
    ) -> None:
        parent = self._find(folder)
        if folder is not None and parent is None:
            return  # closed meanwhile
        if isinstance(result, FolderListingFailure):
            self.status.setText(escape(result.message))
            if parent is not None:
                parent.setChildIndicatorPolicy(
                    QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator
                )
            return
        names = set(result.names) | self._named_in_selection(folder)
        # Read once: Qt recomputes a parent's tick after every child added.
        inherited = None if parent is None else parent.checkState(0)
        items: list[QTreeWidgetItem] = []
        for name in sorted(names, key=lambda n: (n.casefold(), n)):
            path = PurePosixPath(name) if folder is None else folder / name
            item = QTreeWidgetItem([name])
            item.setData(0, _PATH_ROLE, str(path))
            item.setData(0, _LOADED_ROLE, False)
            item.setChildIndicatorPolicy(
                QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator
            )
            item.setFlags(
                item.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsAutoTristate
            )
            if name not in result.names:
                item.setToolTip(0, self.tr("Not found here or in the cloud right now"))
                font = item.font(0)
                font.setItalic(True)
                item.setFont(0, font)
            elif name in result.only_here:
                item.setToolTip(0, self.tr("Only on this computer"))
            elif name in result.only_online:
                item.setToolTip(0, self.tr("Only in the cloud"))
            item.setCheckState(0, self._initial_state(inherited, path))
            items.append(item)
        if parent is None:
            self.tree.addTopLevelItems(items)
        else:
            parent.addChildren(items)
        if parent is None:
            self.ok_button.setEnabled(True)
        else:
            parent.setData(0, _LOADED_ROLE, True)
            if not names:
                parent.setChildIndicatorPolicy(
                    QTreeWidgetItem.ChildIndicatorPolicy.DontShowIndicator
                )
        self.status.setText(escape(result.notice) if result.notice else "")

    def _initial_state(
        self, inherited: Qt.CheckState | None, path: PurePosixPath
    ) -> Qt.CheckState:
        """A folder inside a wholly ticked or unticked one is the same; the
        others are as the earlier selection says."""
        if inherited in (Qt.CheckState.Checked, Qt.CheckState.Unchecked):
            return inherited
        return _STATES[self._earlier.state_of(path)]

    def _named_in_selection(self, folder: PurePosixPath | None) -> set[str]:
        """Names of folders the selection lists directly inside ``folder``,
        or leading to one it lists."""
        names = set()
        for path in (*self._earlier.included, *self._earlier.excluded):
            parts = path.parts
            depth = 0 if folder is None else len(folder.parts)
            if len(parts) > depth and (
                folder is None or PurePosixPath(*parts[:depth]) == folder
            ):
                names.add(parts[depth])
        return names

    def _expanded(self, item: QTreeWidgetItem) -> None:
        if item.data(0, _LOADED_ROLE):
            return
        path = PurePosixPath(item.data(0, _PATH_ROLE))
        if path in self._cancels:
            return
        self._request(path)

    def _find(self, folder: PurePosixPath | None) -> QTreeWidgetItem | None:
        if folder is None:
            return None
        items = self._children(None)
        found: QTreeWidgetItem | None = None
        for part in folder.parts:
            found = next((i for i in items if i.text(0) == part), None)
            if found is None:
                return None
            items = self._children(found)
        return found

    def _children(self, item: QTreeWidgetItem | None) -> list[QTreeWidgetItem]:
        """The items directly under ``item`` (None: the top level)."""
        if item is None:
            found = map(self.tree.topLevelItem, range(self.tree.topLevelItemCount()))
        else:
            found = map(item.child, range(item.childCount()))
        return [child for child in found if child is not None]

    # -- result -------------------------------------------------------------

    def tick_nodes(self) -> list[TickNode]:
        """The tree as it is now."""

        def node(item: QTreeWidgetItem) -> TickNode:
            state = item.checkState(0)
            tick = next(t for t, s in _TICKS.items() if s == state)
            return TickNode(
                PurePosixPath(item.data(0, _PATH_ROLE)),
                tick,
                bool(item.data(0, _LOADED_ROLE)),
                [node(child) for child in self._children(item)],
            )

        return [node(item) for item in self._children(None)]

    def chosen_mode(self) -> SelectionMode:
        return (
            SelectionMode.ONLY
            if self.only_button.isChecked()
            else SelectionMode.EVERYTHING
        )

    def _accept_if_valid(self) -> None:
        try:
            self._selection = selection_from_ticks(
                self.tick_nodes(), self.chosen_mode(), self._earlier
            )
        except (UnresolvedFolderError, DomainValidationError) as error:
            self.status.setText(escape(str(error)))
            return
        self.accept()

    def done(self, result: int) -> None:
        for cancel in list(self._cancels.values()):
            cancel()
        self._cancels.clear()
        super().done(result)
