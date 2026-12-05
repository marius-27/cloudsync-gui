"""Local names the OneDrive client v2.5.12 would not upload (D31).

Expected reasons follow the client's source (src/util.d, src/sync.d).
"""

import os
from collections.abc import Callable
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    CloudAccount,
    CompatibilityFailure,
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
    SelectiveSync,
)
from cloudsync_gui.infrastructure.providers.onedrive.names import (
    MAX_PATH_LENGTH,
    invalid_name_reason,
    onedrive_compatibility,
    path_length,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness

INVALID = CompatibilityProblem.INVALID_NAME
TOO_LONG = CompatibilityProblem.PATH_TOO_LONG
CASE = CompatibilityProblem.CASE_CONFLICT
EVERYTHING = SelectiveSync()


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("CON", "a name reserved by Windows or OneDrive"),
        ("nul.txt", "a name reserved by Windows or OneDrive"),
        ("Com7.tar.gz", "a name reserved by Windows or OneDrive"),
        ("LPT0", "a name reserved by Windows or OneDrive"),
        ("desktop.ini", "a name reserved by Windows or OneDrive"),
        (".lock", "a name reserved by Windows or OneDrive"),
        ("~$report.docx", "starts with ~$"),
        ("site_vti_cnf", "contains _vti_"),
        (" lead", "starts with a space"),
        ("trail ", "ends with a space"),
        ("trail\t", "ends with a space"),
        ("v1.", "ends with a dot"),
        ("a:b", "contains :"),
        ('say "hi"', 'contains "'),
        ("a|b", "contains |"),
        ("why?", "contains ?"),
        ("star*", "contains *"),
        ("x<y>", "contains <"),
        ("back\\slash", "contains \\"),
        ("line\nbreak", "contains a line break"),
        ("caf&#233;", "contains an HTML character code (&#…;)"),
        ("bell\x07", "contains a control character"),
        ("c1\x85x", "contains a control character"),
        ("bad\udcff", "not valid UTF-8"),
    ],
)
def test_names_the_client_refuses(name: str, reason: str) -> None:
    assert invalid_name_reason(name, at_root=False) == reason


@pytest.mark.parametrize(
    "name",
    [
        "Report.docx",
        "con-notes.txt",  # only the part before the first dot is a device
        "console",
        ".hidden",
        "desktop.ini.bak",
        "a.b.c",
        "caf\u00e9 \u00fcn\u00efcode \u03b1",
        "&#x;",
        "&#12345;",  # five digits: the client's pattern takes 1 to 4
        "Forms",  # not at the top
        "[2023] {x} ^$",
    ],
)
def test_names_the_client_accepts(name: str) -> None:
    assert invalid_name_reason(name, at_root=False) is None


def test_forms_only_at_the_top() -> None:
    assert invalid_name_reason("Forms", at_root=True) == (
        "named forms at the top of OneDrive"
    )
    assert invalid_name_reason("forms.txt", at_root=True) is None


def test_path_length_counts_like_the_client() -> None:
    assert path_length(PurePosixPath("a/b.txt")) == len("./a/b.txt")


def make(root: Path, *paths: str) -> None:
    for path in paths:
        target = root / path
        if path.endswith("/"):
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("x")


def issue(problem: CompatibilityProblem, path: str, detail: str) -> CompatibilityIssue:
    return CompatibilityIssue(problem, PurePosixPath(path), detail)


def check(root: Path, selection: SelectiveSync = EVERYTHING) -> CompatibilityReport:
    report = onedrive_compatibility(root, selection)
    assert report is not None
    return report


class TestWalk:
    def test_a_clean_folder(self, tmp_path: Path) -> None:
        make(tmp_path, "a.txt", "Docs/b.txt", "Docs/Sub/")
        assert check(tmp_path) == CompatibilityReport((), 4)

    def test_problems_anywhere_in_the_tree(self, tmp_path: Path) -> None:
        make(tmp_path, "ok.txt", "Docs/a:b.txt", "Docs/Deep/CON", "Forms/")
        assert check(tmp_path).issues == (
            issue(INVALID, "Docs/a:b.txt", "contains :"),
            issue(INVALID, "Docs/Deep/CON", "a name reserved by Windows or OneDrive"),
            issue(INVALID, "Forms", "named forms at the top of OneDrive"),
        )

    def test_a_refused_folder_is_reported_once(self, tmp_path: Path) -> None:
        # The client skips the folder with everything inside it.
        make(tmp_path, "trail./CON", "trail./x.txt")
        report = check(tmp_path)
        assert report.issues == (issue(INVALID, "trail.", "ends with a dot"),)
        assert report.checked_items == 1

    def test_names_differing_only_in_case(self, tmp_path: Path) -> None:
        make(tmp_path, "Plan.txt", "plan.txt", "PLAN.txt", "Dir/x", "dir/y")
        assert check(tmp_path).issues == (
            issue(CASE, "Dir", "also dir"),
            issue(CASE, "PLAN.txt", "also Plan.txt, plan.txt"),
        )

    def test_paths_too_long(self, tmp_path: Path) -> None:
        folder = "d" * 200
        fits = "f" * (MAX_PATH_LENGTH - len(f"./{folder}/") - 1)
        too_long = "g" * (MAX_PATH_LENGTH - len(f"./{folder}/"))
        make(tmp_path, f"{folder}/{fits}", f"{folder}/{too_long}")
        assert check(tmp_path).issues == (
            issue(TOO_LONG, f"{folder}/{too_long}", f"{MAX_PATH_LENGTH} characters"),
        )

    def test_files_the_client_skips_on_purpose(self, tmp_path: Path) -> None:
        make(tmp_path, "~$doc.docx", ".~lock.x#", "a.TMP", "b.swp", "c.partial")
        assert check(tmp_path) == CompatibilityReport((), 0)

    def test_a_folder_named_like_a_skipped_file_is_checked(
        self, tmp_path: Path
    ) -> None:
        make(tmp_path, "~$folder/")
        assert check(tmp_path).issues == (issue(INVALID, "~$folder", "starts with ~$"),)

    def test_only_the_chosen_folders(self, tmp_path: Path) -> None:
        make(
            tmp_path,
            "top:level.txt",
            "Work/a?.txt",
            "Other/b?.txt",
            "Work/Old/c?",
            "Not:chosen/",
        )
        report = check(tmp_path, SelectiveSync.only(["Work"], ["Work/Old"]))
        assert report.issues == (issue(INVALID, "Work/a?.txt", "contains ?"),)

    def test_everything_except(self, tmp_path: Path) -> None:
        make(tmp_path, "a?.txt", "Skip/b?.txt")
        report = check(tmp_path, SelectiveSync.everything_except("Skip"))
        assert report.issues == (issue(INVALID, "a?.txt", "contains ?"),)

    def test_undecodable_names_are_shown_readably(self, tmp_path: Path) -> None:
        os.close(os.open(os.fsencode(tmp_path) + b"/bad\xff", os.O_CREAT, 0o600))
        assert check(tmp_path).issues == (issue(INVALID, "bad�", "not valid UTF-8"),)

    def test_folder_links_are_not_followed(self, tmp_path: Path) -> None:
        make(tmp_path, "Real/a?.txt")
        (tmp_path / "Loop").symlink_to(tmp_path, target_is_directory=True)
        report = check(tmp_path)
        assert report.issues == (issue(INVALID, "Real/a?.txt", "contains ?"),)

    def test_a_missing_folder_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(OSError):
            onedrive_compatibility(tmp_path / "gone", EVERYTHING)

    def test_cancelled(self, tmp_path: Path) -> None:
        make(tmp_path, "a?.txt")
        assert (
            onedrive_compatibility(tmp_path, EVERYTHING, cancelled=lambda: True) is None
        )


class SameThread:
    """Runs the work at once; holds its result until :meth:`deliver`."""

    def __init__(self) -> None:
        self.waiting: list[Callable[[], None]] = []

    def __call__(
        self, work: Callable[[], object], on_done: Callable[[object], None]
    ) -> None:
        result = work()
        self.waiting.append(lambda: on_done(result))

    def deliver(self) -> None:
        for call in self.waiting:
            call()
        self.waiting.clear()


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    harness = Harness(tmp_path)
    harness.provider._background = SameThread()
    return harness


def background(harness: Harness) -> SameThread:
    runner = harness.provider._background
    assert isinstance(runner, SameThread)
    return runner


class TestProvider:
    def test_reports_the_local_folder(self, harness: Harness) -> None:
        account: CloudAccount = harness.account
        make(account.sync_target.local_path, "a?.txt", "b.txt")
        results: list[object] = []
        harness.provider.check_compatibility(account, results.append)
        background(harness).deliver()
        assert results == [
            CompatibilityReport((issue(INVALID, "a?.txt", "contains ?"),), 2)
        ]
        # Neither the client nor the account's status is involved.
        assert harness.runner.runs == []
        assert harness.changes == []

    def test_a_missing_local_folder(self, harness: Harness) -> None:
        results: list[object] = []
        harness.provider.check_compatibility(harness.account, results.append)
        background(harness).deliver()
        (result,) = results
        assert isinstance(result, CompatibilityFailure)
        assert result.message.startswith("Could not read the local folder:")

    def test_cancelling_reports_nothing(self, harness: Harness) -> None:
        make(harness.account.sync_target.local_path, "a.txt")
        results: list[object] = []
        cancel = harness.provider.check_compatibility(harness.account, results.append)
        cancel()
        background(harness).deliver()
        assert results == []
