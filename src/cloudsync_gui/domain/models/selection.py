"""Which folders of an account are synchronized (FR-03, D26).

A selection is either *everything, except some folders* or *only some
folders*, in both cases possibly without some of their sub-folders. Only
exact folder paths are used, relative to the synchronized root (the local
folder and the cloud folder alike), never wildcards: the engines read
patterns differently (OneDrive ignores case, Google Drive does not), and a
pattern that matches less than intended can make files look deleted.

Each engine gets the selection translated into its own rules (OneDrive's
``sync_list``, rclone's filters). Changing it needs a full comparison of
both sides, which only runs once the user has confirmed it; local copies of
folders that are no longer selected stay on disk.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import PurePosixPath

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.provider import ProviderType


class SelectionMode(StrEnum):
    EVERYTHING = "everything"
    """Every folder, except the excluded ones."""
    ONLY = "only"
    """Only the included folders (and the folders leading to them), except
    the excluded ones inside them."""


class FolderState(StrEnum):
    """How a folder appears in a folder browser with tick boxes."""

    SELECTED = "selected"
    """Synchronized with everything in it."""
    PARTIAL = "partial"
    """Some of its contents are synchronized: it leads to an included
    folder, or holds an excluded one."""
    EXCLUDED = "excluded"
    """Not synchronized at all."""


def folder_path(text: str | PurePosixPath) -> PurePosixPath:
    """A folder path relative to the synchronized root, checked.

    A leading ``/`` is accepted (``/Documents/Invoices``) and dropped.

    Raises:
        DomainValidationError: Empty, the root itself, ``.`` or ``..``
            components, or a control character such as a new line (the
            engines' rule files have one rule per line).
    """
    raw = str(text)
    if any(ord(character) < 32 or ord(character) == 127 for character in raw):
        raise DomainValidationError(
            f"A folder path must not contain control characters: {raw!r}"
        )
    parts = raw.strip("/").split("/")
    if parts == [""] or any(part in ("", ".", "..") for part in parts):
        raise DomainValidationError(
            f"Not a folder inside the synchronized folder: {raw!r}"
        )
    return PurePosixPath(*parts)


def _inside(path: PurePosixPath, folder: PurePosixPath) -> bool:
    """Whether ``path`` is ``folder`` or lies in it (whole components)."""
    return path == folder or path.is_relative_to(folder)


def _outermost(paths: Iterable[PurePosixPath]) -> tuple[PurePosixPath, ...]:
    """Sorted, without duplicates and without paths inside another one."""
    unique = sorted(set(paths))
    kept: list[PurePosixPath] = []
    for path in unique:
        if not any(_inside(path, other) for other in kept):
            kept.append(path)
    return tuple(kept)


@dataclass(frozen=True, slots=True)
class SelectiveSync:
    """An account's selection; the default synchronizes everything.

    Paths are normalized on creation: sorted, without duplicates, and
    without folders inside another listed one (including ``Photos`` already
    includes ``Photos/2024``).
    """

    mode: SelectionMode = SelectionMode.EVERYTHING
    included: tuple[PurePosixPath, ...] = ()
    excluded: tuple[PurePosixPath, ...] = ()

    def __post_init__(self) -> None:
        included = _outermost(folder_path(p) for p in self.included)
        excluded = _outermost(folder_path(p) for p in self.excluded)
        if self.mode is SelectionMode.EVERYTHING and included:
            raise DomainValidationError(
                "Folders are only listed as included when not everything is "
                "synchronized"
            )
        if self.mode is SelectionMode.ONLY:
            if not included:
                raise DomainValidationError("Choose at least one folder to synchronize")
            for folder in excluded:
                if not any(
                    folder != top and folder.is_relative_to(top) for top in included
                ):
                    raise DomainValidationError(
                        f"The excluded folder {folder} is not inside a folder "
                        "that is synchronized"
                    )
        object.__setattr__(self, "included", included)
        object.__setattr__(self, "excluded", excluded)

    @classmethod
    def everything_except(cls, *excluded: str | PurePosixPath) -> SelectiveSync:
        return cls(SelectionMode.EVERYTHING, (), tuple(map(folder_path, excluded)))

    @classmethod
    def only(
        cls,
        included: Iterable[str | PurePosixPath],
        excluded: Iterable[str | PurePosixPath] = (),
    ) -> SelectiveSync:
        return cls(
            SelectionMode.ONLY,
            tuple(map(folder_path, included)),
            tuple(map(folder_path, excluded)),
        )

    @property
    def is_everything(self) -> bool:
        """Whether every folder is synchronized (no selection at all)."""
        return self.mode is SelectionMode.EVERYTHING and not self.excluded

    def synchronizes(self, path: str | PurePosixPath) -> bool:
        """Whether a file or folder at ``path`` is synchronized.

        A folder leading to an included one is not: only what is inside
        the included folder is. A file directly in the root is synchronized
        only when everything is.
        """
        relative = folder_path(path)
        if any(_inside(relative, folder) for folder in self.excluded):
            return False
        if self.mode is SelectionMode.EVERYTHING:
            return True
        return any(_inside(relative, folder) for folder in self.included)

    def state_of(self, folder: str | PurePosixPath) -> FolderState:
        """The tick-box state of ``folder`` in a folder browser."""
        relative = folder_path(folder)
        if any(_inside(relative, excluded) for excluded in self.excluded):
            return FolderState.EXCLUDED
        holds_excluded = any(
            excluded.is_relative_to(relative) for excluded in self.excluded
        )
        if self.mode is SelectionMode.EVERYTHING or any(
            _inside(relative, included) for included in self.included
        ):
            return FolderState.PARTIAL if holds_excluded else FolderState.SELECTED
        if any(included.is_relative_to(relative) for included in self.included):
            return FolderState.PARTIAL
        return FolderState.EXCLUDED


def needs_full_comparison(old: SelectiveSync, new: SelectiveSync) -> bool:
    """Whether changing from ``old`` to ``new`` needs a confirmed full
    comparison of both sides (D26).

    Every change does: both engines require it (OneDrive ``--resync`` when
    ``sync_list`` changes, ``bisync --resync`` when the filters change).
    """
    return old != new


SELECTIVE_SYNC_PROVIDERS = frozenset({ProviderType.ONEDRIVE, ProviderType.GOOGLE_DRIVE})
"""Services whose engine applies a selection (OneDrive: D28, rclone: D29)."""


def supports_selection(provider: ProviderType) -> bool:
    """Whether only some folders of an account of ``provider`` can be
    synchronized."""
    return provider in SELECTIVE_SYNC_PROVIDERS


_ONEDRIVE_FORBIDDEN = frozenset('"*:<>?\\|')
"""Characters OneDrive does not allow in names; its rules files would also
read some of them as patterns or separators."""


def selection_problem(provider: ProviderType, selection: SelectiveSync) -> str | None:
    """Why the service cannot synchronize ``selection``, if it cannot."""
    if provider is not ProviderType.ONEDRIVE:
        return None
    for path in (*selection.included, *selection.excluded):
        for name in path.parts:
            forbidden = sorted(_ONEDRIVE_FORBIDDEN.intersection(name))
            if forbidden:
                return (
                    f"OneDrive does not allow {' '.join(forbidden)} in folder "
                    f"names: {path}"
                )
            if name != name.strip():
                return (
                    "OneDrive does not allow spaces at the start or end of "
                    f"folder names: {path}"
                )
    return None
