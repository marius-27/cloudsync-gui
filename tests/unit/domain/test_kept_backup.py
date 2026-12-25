"""A file kept aside, and where it is on disk (D37)."""

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models import AccountId, KeptBackup

KEPT = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def test_the_kept_file_keeps_its_place_inside_the_run_folder() -> None:
    backup = KeptBackup(
        account_id=AccountId("work"),
        run_folder=Path("/backups/work/2026-12-02_09-00-00"),
        path=PurePosixPath("docs/plan.txt"),
        taken_at=KEPT,
        size=4,
        modified_at=KEPT,
    )
    assert backup.file == Path("/backups/work/2026-12-02_09-00-00/docs/plan.txt")
    assert not backup.beside_original
