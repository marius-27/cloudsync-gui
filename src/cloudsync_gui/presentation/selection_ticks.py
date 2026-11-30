"""Turning the ticks of a folder tree into a selection (D26), without Qt.

The tree shows one state per folder: ticked (with everything in it),
unticked, or partly ticked. What partly ticked folders mean for folders
created *later* depends on the style the user picked:

* everything except the unticked folders: new folders are synchronized;
* only the ticked folders: new folders are not.

Folders are listed lazily, so a partly ticked folder may never have been
opened. Its part of the earlier selection is then kept as it was.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import PurePosixPath

from cloudsync_gui.domain.models import SelectionMode, SelectiveSync


class Tick(StrEnum):
    TICKED = "ticked"
    UNTICKED = "unticked"
    PARTIAL = "partial"


@dataclass(slots=True)
class TickNode:
    path: PurePosixPath
    tick: Tick
    loaded: bool = False
    """Whether its sub-folders were listed (and are in ``children``)."""
    children: list[TickNode] = field(default_factory=list)


class UnresolvedFolderError(ValueError):
    """A partly ticked folder that was never opened cannot be expressed in
    the chosen style; the user has to open it and choose."""

    def __init__(self, folder: PurePosixPath) -> None:
        super().__init__(f"Open the folder {folder} and choose what to keep in it.")
        self.folder = folder


def _strictly_inside(path: PurePosixPath, folder: PurePosixPath) -> bool:
    return path != folder and path.is_relative_to(folder)


def _inside(path: PurePosixPath, folder: PurePosixPath) -> bool:
    return path == folder or path.is_relative_to(folder)


def selection_from_ticks(
    roots: list[TickNode], mode: SelectionMode, earlier: SelectiveSync
) -> SelectiveSync:
    """The selection the ticks describe in ``mode``.

    Raises:
        UnresolvedFolderError: See the class.
        DomainValidationError: Only ticked folders, but none is ticked.
    """
    included: list[PurePosixPath] = []
    excluded: list[PurePosixPath] = []

    def keep_earlier(node: TickNode) -> None:
        """An unopened partly ticked folder keeps what ``earlier`` said."""
        inner_excluded = [e for e in earlier.excluded if _strictly_inside(e, node.path)]
        if earlier.mode is SelectionMode.EVERYTHING or any(
            _inside(node.path, i) for i in earlier.included
        ):
            # Synchronized, except some folders inside it.
            if mode is SelectionMode.ONLY:
                included.append(node.path)
            excluded.extend(inner_excluded)
            return
        # It only leads to included folders.
        if mode is SelectionMode.EVERYTHING:
            raise UnresolvedFolderError(node.path)
        included.extend(i for i in earlier.included if _strictly_inside(i, node.path))
        excluded.extend(inner_excluded)

    def visit(node: TickNode, *, inside_kept: bool) -> None:
        """``inside_kept``: everything not unticked is synchronized (the
        EVERYTHING style); otherwise only ticked folders are."""
        if node.tick is Tick.TICKED:
            if not inside_kept:
                included.append(node.path)
            return
        if node.tick is Tick.UNTICKED:
            if inside_kept:
                excluded.append(node.path)
            return
        if not node.loaded:
            keep_earlier(node)
            return
        for child in node.children:
            visit(child, inside_kept=inside_kept)

    everything = mode is SelectionMode.EVERYTHING
    for root in roots:
        visit(root, inside_kept=everything)
    if everything:
        return SelectiveSync(SelectionMode.EVERYTHING, (), tuple(excluded))
    return SelectiveSync(SelectionMode.ONLY, tuple(included), tuple(excluded))
