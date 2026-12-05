"""Which folders of an account are synchronized (D26)."""

from pathlib import PurePosixPath

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    FolderState,
    ProviderType,
    SelectionMode,
    SelectiveSync,
    folder_path,
    needs_full_comparison,
    selection_problem,
)

P = PurePosixPath


class TestFolderPaths:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("Documents", P("Documents")),
            ("/Documents/Invoices", P("Documents/Invoices")),
            ("Documents/Invoices/", P("Documents/Invoices")),
            ("Photos [2023]", P("Photos [2023]")),  # names, not patterns
            ("Café *draft*", P("Café *draft*")),
        ],
    )
    def test_relative_to_the_synchronized_root(
        self, text: str, expected: PurePosixPath
    ) -> None:
        assert folder_path(text) == expected

    @pytest.mark.parametrize(
        "text",
        ["", "/", ".", "..", "a/../b", "a//b", "./a", "a\nb", "a\tb", "a\x7fb"],
    )
    def test_anything_else_is_refused(self, text: str) -> None:
        with pytest.raises(DomainValidationError):
            folder_path(text)


class TestShape:
    def test_the_default_is_everything(self) -> None:
        selection = SelectiveSync()
        assert selection.is_everything
        assert selection.mode is SelectionMode.EVERYTHING

    def test_paths_are_normalized(self) -> None:
        selection = SelectiveSync.only(
            ["Work", "/Photos/", "Photos/2024", "Work"],
            ["Photos/2024/Raw", "Photos/2024/Raw/Big", "Work/Old"],
        )
        assert selection.included == (P("Photos"), P("Work"))
        assert selection.excluded == (P("Photos/2024/Raw"), P("Work/Old"))
        assert selection == SelectiveSync.only(
            ["Work", "Photos"], ["Work/Old", "Photos/2024/Raw"]
        )

    def test_everything_but_some_folders(self) -> None:
        selection = SelectiveSync.everything_except("Videos", "Videos/Old", "Tmp")
        assert not selection.is_everything
        assert selection.excluded == (P("Tmp"), P("Videos"))

    def test_only_needs_a_folder(self) -> None:
        with pytest.raises(DomainValidationError, match="at least one"):
            SelectiveSync.only([])

    def test_everything_lists_no_included_folders(self) -> None:
        with pytest.raises(DomainValidationError):
            SelectiveSync(SelectionMode.EVERYTHING, (P("Work"),))

    @pytest.mark.parametrize(
        "excluded",
        ["Work", "Photos", "Elsewhere/Old", "Wor"],  # same, outside, a prefix
    )
    def test_an_exclusion_must_lie_inside_a_selected_folder(
        self, excluded: str
    ) -> None:
        with pytest.raises(DomainValidationError, match="not inside"):
            SelectiveSync.only(["Work"], [excluded])

    def test_an_excluded_parent_of_an_included_folder_is_refused(self) -> None:
        with pytest.raises(DomainValidationError):
            SelectiveSync.only(["Work/Reports"], ["Work"])

    def test_bad_paths_are_refused_from_any_constructor(self) -> None:
        with pytest.raises(DomainValidationError):
            SelectiveSync(SelectionMode.ONLY, (P("../outside"),))


class TestWhatIsSynchronized:
    SELECTION = SelectiveSync.only(["Work", "Photos/2024"], ["Work/Old"])

    @pytest.mark.parametrize(
        ("path", "synchronized"),
        [
            ("Work", True),
            ("Work/report.pdf", True),
            ("Work/Old", False),
            ("Work/Old/x.txt", False),
            ("Work/Older/x.txt", True),  # whole components only
            ("Workshop/x.txt", False),
            ("Photos", False),  # only leads to Photos/2024
            ("Photos/2024/a.jpg", True),
            ("Photos/2023/a.jpg", False),
            ("notes.txt", False),
        ],
    )
    def test_only_some_folders(self, path: str, synchronized: bool) -> None:
        assert self.SELECTION.synchronizes(path) is synchronized

    @pytest.mark.parametrize(
        ("path", "synchronized"),
        [("notes.txt", True), ("Videos/a.mp4", False), ("Videos2/a.mp4", True)],
    )
    def test_everything_except(self, path: str, synchronized: bool) -> None:
        selection = SelectiveSync.everything_except("Videos")
        assert selection.synchronizes(path) is synchronized


class TestFolderBrowserStates:
    @pytest.mark.parametrize(
        ("folder", "state"),
        [
            ("Work", FolderState.PARTIAL),  # holds Work/Old
            ("Work/Old", FolderState.EXCLUDED),
            ("Work/Old/Deeper", FolderState.EXCLUDED),
            ("Work/New", FolderState.SELECTED),
            ("Photos", FolderState.PARTIAL),  # leads to Photos/2024
            ("Photos/2024", FolderState.SELECTED),
            ("Photos/2023", FolderState.EXCLUDED),
            ("Music", FolderState.EXCLUDED),
        ],
    )
    def test_only_some_folders(self, folder: str, state: FolderState) -> None:
        selection = SelectiveSync.only(["Work", "Photos/2024"], ["Work/Old"])
        assert selection.state_of(folder) is state

    @pytest.mark.parametrize(
        ("folder", "state"),
        [
            ("Music", FolderState.SELECTED),
            ("Videos", FolderState.EXCLUDED),
            ("Media", FolderState.PARTIAL),
            ("Media/Raw", FolderState.EXCLUDED),
        ],
    )
    def test_everything_except(self, folder: str, state: FolderState) -> None:
        selection = SelectiveSync.everything_except("Videos", "Media/Raw")
        assert selection.state_of(folder) is state


def test_every_change_needs_a_confirmed_full_comparison() -> None:
    everything = SelectiveSync()
    assert not needs_full_comparison(everything, SelectiveSync())
    assert needs_full_comparison(everything, SelectiveSync.everything_except("X"))
    assert needs_full_comparison(
        SelectiveSync.only(["A"]), SelectiveSync.only(["A", "B"])
    )
    # The same selection written differently is no change.
    assert not needs_full_comparison(
        SelectiveSync.only(["A", "A/B"]), SelectiveSync.only(["/A/"])
    )


class TestWhatTheServiceAllows:
    @pytest.mark.parametrize(
        ("folder", "problem"),
        [
            ("Work/Q1", None),
            ("Work/a:b", "OneDrive does not allow : in folder names: Work/a:b"),
            ("x<y>|z", "OneDrive does not allow < > | in folder names: x<y>|z"),
            ("Work/ Q1", "spaces at the start or end of folder names: Work/ Q1"),
            ("Work/Q1 /x", "spaces at the start or end of folder names: Work/Q1 /x"),
        ],
    )
    def test_onedrive_names(self, folder: str, problem: str | None) -> None:
        for selection in (
            SelectiveSync.only([folder]),
            SelectiveSync.everything_except(folder),
        ):
            found = selection_problem(ProviderType.ONEDRIVE, selection)
            if problem is None:
                assert found is None
            else:
                assert found is not None and found.endswith(problem)

    def test_google_drive_allows_any_name(self) -> None:
        selection = SelectiveSync.only(["a:b", " x"])
        assert selection_problem(ProviderType.GOOGLE_DRIVE, selection) is None

    def test_everything_has_no_names_to_check(self) -> None:
        assert selection_problem(ProviderType.ONEDRIVE, SelectiveSync()) is None
