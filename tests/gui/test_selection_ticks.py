"""Ticks of a folder tree turned into a selection (pure, no Qt needed)."""

from pathlib import PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import SelectionMode, SelectiveSync
from cloudsync_gui.presentation.selection_ticks import (
    Tick,
    TickNode,
    UnresolvedFolderError,
    selection_from_ticks,
)

P = PurePosixPath
T, U, H = Tick.TICKED, Tick.UNTICKED, Tick.PARTIAL
EVERYTHING, ONLY = SelectionMode.EVERYTHING, SelectionMode.ONLY
NOTHING_EARLIER = SelectiveSync()


def n(
    path: str, tick: Tick, *children: TickNode, loaded: bool | None = None
) -> TickNode:
    return TickNode(
        P(path), tick, bool(children) if loaded is None else loaded, list(children)
    )


def tree() -> list[TickNode]:
    """Work (partly: Old unticked), Photos (partly: 2024 only), Music."""
    return [
        n("Work", H, n("Work/New", T), n("Work/Old", U)),
        n("Photos", H, n("Photos/2023", U), n("Photos/2024", T)),
        n("Music", U),
        n("Books", T),
    ]


def test_everything_except_the_unticked_folders() -> None:
    assert selection_from_ticks(tree(), EVERYTHING, NOTHING_EARLIER) == (
        SelectiveSync.everything_except("Work/Old", "Photos/2023", "Music")
    )


def test_only_the_ticked_folders() -> None:
    assert selection_from_ticks(tree(), ONLY, NOTHING_EARLIER) == SelectiveSync.only(
        ["Work/New", "Photos/2024", "Books"]
    )


def test_all_ticked_is_everything() -> None:
    roots = [n("Work", T), n("Music", T)]
    assert selection_from_ticks(roots, EVERYTHING, NOTHING_EARLIER).is_everything


def test_only_with_nothing_ticked_is_refused() -> None:
    with pytest.raises(DomainValidationError, match="at least one"):
        selection_from_ticks([n("Work", U)], ONLY, NOTHING_EARLIER)


class TestFoldersNeverOpened:
    """A partly ticked folder that was not opened keeps its earlier part."""

    def test_its_exclusions_are_kept(self) -> None:
        earlier = SelectiveSync.everything_except("Work/Old/Big", "Music")
        roots = [n("Work", H, loaded=False), n("Music", U), n("Books", T)]
        assert selection_from_ticks(roots, EVERYTHING, earlier) == earlier
        assert selection_from_ticks(roots, ONLY, earlier) == SelectiveSync.only(
            ["Work", "Books"], ["Work/Old/Big"]
        )

    def test_folders_it_leads_to_are_kept(self) -> None:
        earlier = SelectiveSync.only(["Photos/2024", "Photos/2025/Best"])
        roots = [n("Photos", H, loaded=False), n("Books", T)]
        assert selection_from_ticks(roots, ONLY, earlier) == SelectiveSync.only(
            ["Photos/2024", "Photos/2025/Best", "Books"]
        )

    def test_in_an_included_folder_its_exclusions_are_kept(self) -> None:
        earlier = SelectiveSync.only(["Work"], ["Work/Old/Big"])
        roots = [n("Work", H, n("Work/Old", H, loaded=False), n("Work/New", T))]
        assert selection_from_ticks(roots, ONLY, earlier) == SelectiveSync.only(
            ["Work/Old", "Work/New"], ["Work/Old/Big"]
        )

    def test_when_it_cannot_be_kept_the_user_is_asked_to_open_it(self) -> None:
        earlier = SelectiveSync.only(["Photos/2024"])
        roots = [n("Photos", H, loaded=False)]
        with pytest.raises(UnresolvedFolderError, match="Photos") as caught:
            selection_from_ticks(roots, EVERYTHING, earlier)
        assert caught.value.folder == P("Photos")
