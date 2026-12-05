"""The bisync command line, checked against the real rclone engine.

Uses the download tests' stand-in for rclone (the ``gdrive`` remote is a
local folder). Two-way runs are not wired into the provider yet; these tests
only prove that rclone accepts the command and that, without the listings
of an earlier run, it refuses to touch anything.
"""

import os
import subprocess
from pathlib import Path

from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleDriveCommandBuilder,
    probe_capabilities,
)
from tests.integration.test_google_drive_download import (
    REAL_RCLONE,
    Setup,
    pytestmark,
)

__all__ = ["pytestmark"]


def run(setup: Setup, workdir: Path) -> subprocess.CompletedProcess[str]:
    spec = GoogleDriveCommandBuilder(setup.rclone).bisync(
        setup.store.files(setup.account.id),
        setup.local,
        setup.account.sync_target.remote_path,
        workdir=workdir,
        local_backup_dir=setup.backups / "run",
    )
    environment = {
        name: value
        for name, value in os.environ.items()
        if not name.startswith("RCLONE_")
    }
    return subprocess.run(
        [str(spec.program), *spec.arguments],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_installed_rclone_has_every_option() -> None:
    assert REAL_RCLONE is not None
    capabilities = probe_capabilities(Path(REAL_RCLONE))
    assert capabilities.problem is None


def test_without_earlier_listings_nothing_is_touched(tmp_path: Path) -> None:
    setup = Setup(tmp_path)
    setup.local.mkdir()
    (setup.local / "only-local.txt").write_text("local")
    setup.remote.mkdir()
    (setup.remote / "only-online.txt").write_text("online")
    workdir = tmp_path / "state" / "bisync"

    result = run(setup, workdir)

    assert result.returncode == 7, result.stderr
    assert "unknown flag" not in result.stderr
    assert [p.name for p in setup.local.iterdir()] == ["only-local.txt"]
    assert [p.name for p in setup.remote.iterdir()] == ["only-online.txt"]
    assert not setup.backups.exists()
    # The state stays in the account's own folder, never ~/.cache/rclone.
    assert workdir.is_dir()
