"""Files rclone bisync found changed on both sides (stage 15).

The lines are those rclone v1.76.0 printed in real two-way runs between
two local folders, with each ``--conflict-resolve`` choice.
"""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import SyncConflict
from cloudsync_gui.infrastructure.processes import OutputStream, ProcessResult
from cloudsync_gui.infrastructure.processes.contract import ExitStatus
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    CONFLICT_SUFFIX,
)
from cloudsync_gui.infrastructure.providers.google_drive.output import (
    BisyncConflict,
    BisyncConflictReader,
)
from tests.unit.infrastructure.google_drive.test_download import OK
from tests.unit.infrastructure.google_drive.test_provider import NOW, Harness
from tests.unit.infrastructure.google_drive.test_two_way import reconciled

LOCAL = "/home/u/Google Drive"
WARNING = "NOTICE: - WARNING           New or changed in both paths                - {}"
RENAMED = (
    "NOTICE: - Path{side}             Renaming Path{side} copy"
    "                         - {spec}"
)
WINNER = (
    "NOTICE: - Path{side}             Not renaming Path{side} copy, as it was "
    "determined the winner - {spec}"
)
QUEUED = "NOTICE: - Path1             Queue copy to Path2                         - x"


def read(*lines: str) -> tuple[BisyncConflict, ...]:
    reader = BisyncConflictReader(CONFLICT_SUFFIX)
    for line in lines:
        reader.feed(line)
    return reader.result()


def p(text: str) -> PurePosixPath:
    return PurePosixPath(text)


def test_both_versions_renamed() -> None:
    assert read(
        WARNING.format("notes/plan.txt"),
        RENAMED.format(side=1, spec=f"{LOCAL}/notes/plan.txt.conflict1"),
        QUEUED,
        RENAMED.format(side=2, spec="gdrive:/Shared/notes/plan.txt.conflict2"),
    ) == (
        BisyncConflict(
            p("notes/plan.txt"),
            p("notes/plan.txt.conflict1"),
            p("notes/plan.txt.conflict2"),
        ),
    )


def test_numbers_are_read_not_assumed() -> None:
    assert read(
        WARNING.format("f.txt"),
        RENAMED.format(side=1, spec=f"{LOCAL}/f.txt.conflict3"),
        RENAMED.format(side=2, spec="gdrive:/f.txt.conflict4"),
    ) == (BisyncConflict(p("f.txt"), p("f.txt.conflict3"), p("f.txt.conflict4")),)


@pytest.mark.parametrize(
    ("winner", "expected"),
    [
        (2, BisyncConflict(p("f.txt"), p("f.txt.conflict1"), p("f.txt"))),
        (1, BisyncConflict(p("f.txt"), p("f.txt"), p("f.txt.conflict1"))),
    ],
)
def test_a_winner_keeps_the_name(winner: int, expected: BisyncConflict) -> None:
    loser = 3 - winner
    loser_spec = f"{LOCAL}/f.txt.conflict1" if loser == 1 else "gdrive:/f.txt.conflict1"
    winner_spec = f"{LOCAL}/f.txt" if winner == 1 else "gdrive:/f.txt"
    lines = {
        loser: RENAMED.format(side=loser, spec=loser_spec),
        winner: WINNER.format(side=winner, spec=winner_spec),
    }
    assert read(WARNING.format("f.txt"), lines[1], lines[2]) == (expected,)


def test_names_with_separators_and_suffix_like_text() -> None:
    # The old reader cut "with - dash.txt" down to "dash.txt".
    name = "with - dash.conflict1 - x.txt"
    assert read(
        WARNING.format(name),
        RENAMED.format(side=1, spec=f"{LOCAL}/{name}.conflict1"),
        RENAMED.format(side=2, spec=f"gdrive:/{name}.conflict2"),
    ) == (BisyncConflict(p(name), p(f"{name}.conflict1"), p(f"{name}.conflict2")),)


def test_several_conflicts_in_order() -> None:
    found = read(
        WARNING.format("a.txt"),
        RENAMED.format(side=1, spec=f"{LOCAL}/a.txt.conflict1"),
        WARNING.format("b.txt"),
        RENAMED.format(side=2, spec="gdrive:/b.txt.conflict2"),
    )
    assert found == (
        BisyncConflict(p("a.txt"), p("a.txt.conflict1"), None),
        BisyncConflict(p("b.txt"), None, p("b.txt.conflict2")),
    )


def test_renames_of_other_files_are_not_taken() -> None:
    assert read(
        WARNING.format("plan.txt"),
        RENAMED.format(side=1, spec=f"{LOCAL}/old-plan.txt.conflict1"),
        RENAMED.format(side=2, spec="gdrive:/plan.txt.conflict1.bak"),
    ) == (BisyncConflict(p("plan.txt")),)


@pytest.mark.parametrize("line", [QUEUED, "NOTICE: Bisync successful", ""])
def test_other_lines_report_nothing(line: str) -> None:
    assert read(line, RENAMED.format(side=1, spec=f"{LOCAL}/x.conflict1")) == ()


@pytest.mark.parametrize("path", ["/abs.txt", "../up.txt"])
def test_unsafe_paths_are_ignored(path: str) -> None:
    assert read(WARNING.format(path)) == ()


class TestProvider:
    def run_with_conflict(
        self, harness: Harness, result: ProcessResult = OK
    ) -> list[tuple[SyncConflict, ...]]:
        reported: list[tuple[SyncConflict, ...]] = []
        harness.provider._on_conflicts = reported.append
        account = reconciled(harness)
        harness.provider.sync_now(account)
        run = harness.runner.last
        local = account.sync_target.local_path
        for line in (
            WARNING.format("plan.txt"),
            RENAMED.format(side=1, spec=f"{local}/plan.txt.conflict1"),
            RENAMED.format(side=2, spec="gdrive:/plan.txt.conflict2"),
        ):
            run.emit(line, OutputStream.STDERR)
        assert reported == []  # only once the run has ended
        run.finish(result)
        return reported

    def test_reported_once_the_run_ends(self, harness: Harness) -> None:
        assert self.run_with_conflict(harness) == [
            (
                SyncConflict(
                    account_id=harness.account().id,
                    path=p("plan.txt"),
                    detected_at=NOW,
                    local_copy=p("plan.txt.conflict1"),
                    online_copy=p("plan.txt.conflict2"),
                ),
            )
        ]

    def test_reported_even_if_the_run_fails(self, harness: Harness) -> None:
        failed = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=2)
        (conflicts,) = self.run_with_conflict(harness, failed)
        assert conflicts[0].path == p("plan.txt")

    def test_nothing_reported_without_conflicts(self, harness: Harness) -> None:
        reported: list[object] = []
        harness.provider._on_conflicts = reported.append
        account = reconciled(harness)
        harness.provider.sync_now(account)
        harness.runner.last.finish(OK)
        assert reported == []


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def test_a_winner_line_of_another_file_is_not_taken() -> None:
    assert read(
        WARNING.format("plan.txt"),
        WINNER.format(side=1, spec=f"{LOCAL}/other.txt"),
    ) == (BisyncConflict(p("plan.txt")),)
