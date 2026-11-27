"""The rclone bisync configuration: policy, command line and path limits."""

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.infrastructure.providers.google_drive import (
    FORBIDDEN_OPTIONS,
    FORBIDDEN_SUBCOMMANDS,
    REQUIRED_BISYNC_OPTIONS,
    BisyncPolicy,
    ConflictResolution,
    GoogleDriveCommandBuilder,
    paths_fit_state_names,
)
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    GLOBAL_OPTIONS,
)
from tests.unit.infrastructure.google_drive.test_download import FILES
from tests.unit.infrastructure.google_drive.test_provider import RCLONE

LOCAL = Path("/home/u/Drive")
WORKDIR = Path("/state/work/bisync")
BACKUP = Path("/data/backups/work/run")
REMOTE = PurePosixPath("/Work")


def build(
    local: Path = LOCAL,
    remote: PurePosixPath = REMOTE,
    *,
    workdir: Path = WORKDIR,
    backup: Path = BACKUP,
    policy: BisyncPolicy | None = None,
) -> tuple[str, ...]:
    spec = GoogleDriveCommandBuilder(RCLONE).bisync(
        FILES,
        local,
        remote,
        workdir=workdir,
        local_backup_dir=backup,
        policy=policy,
    )
    return spec.arguments


class TestPolicy:
    def test_safe_defaults(self) -> None:
        assert BisyncPolicy().options() == (
            "--max-delete",
            "50",
            "--conflict-resolve",
            "none",
            "--conflict-loser",
            "num",
            "--conflict-suffix",
            "conflict",
            "--compare",
            "size,modtime",
            "--resilient",
            "--recover",
            "--max-lock",
            "2m",
        )

    def test_custom_values(self) -> None:
        policy = BisyncPolicy(
            max_delete_percent=10,
            conflict_resolution=ConflictResolution.NEWER,
            max_lock_minutes=15,
        )
        options = policy.options()
        assert options[options.index("--max-delete") + 1] == "10"
        assert options[options.index("--conflict-resolve") + 1] == "newer"
        assert options[options.index("--max-lock") + 1] == "15m"

    @pytest.mark.parametrize("percent", [0, 101, -5, True, 50.0])
    def test_deletion_limit_is_validated(self, percent: object) -> None:
        with pytest.raises(ValueError, match="percent"):
            BisyncPolicy(max_delete_percent=percent)  # type: ignore[arg-type]

    @pytest.mark.parametrize("minutes", [0, 1, True, 2.5])
    def test_lock_expiry_is_validated(self, minutes: object) -> None:
        with pytest.raises(ValueError, match="minutes"):
            BisyncPolicy(max_lock_minutes=minutes)  # type: ignore[arg-type]

    def test_conflict_values_are_rclone_choices(self) -> None:
        assert {c.value for c in ConflictResolution} <= {
            "none",
            "path1",
            "path2",
            "newer",
            "older",
            "larger",
            "smaller",
        }


class TestBisyncCommand:
    def test_exact_arguments(self) -> None:
        arguments = build()
        start = arguments.index("bisync")
        assert arguments[start : start + 7] == (
            "bisync",
            "/home/u/Drive",
            "gdrive:/Work",
            "--workdir",
            "/state/work/bisync",
            "--backup-dir1",
            "/data/backups/work/run",
        )
        assert arguments[start + 7 :] == BisyncPolicy().options()
        assert arguments[:2] == ("--config", "/cfg/work/rclone.conf")

    def test_never_resync_force_or_online_backup(self) -> None:
        arguments = set(build())
        assert not arguments & FORBIDDEN_OPTIONS
        assert not arguments & FORBIDDEN_SUBCOMMANDS
        assert "--backup-dir2" not in arguments  # D14: Drive history and trash

    def test_every_bisync_option_is_checked_at_detection(self) -> None:
        # An option missing from an rclone build must make it "unsupported"
        # instead of failing at the first run.
        arguments = build()
        bisync_options = {
            argument
            for argument in arguments[arguments.index("bisync") :]
            if argument.startswith("--")
        }
        assert bisync_options <= set(REQUIRED_BISYNC_OPTIONS) | set(GLOBAL_OPTIONS)

    @pytest.mark.parametrize(
        ("workdir", "backup"),
        [
            (Path("/home/u/Drive/.state"), BACKUP),
            (Path("/home/u"), BACKUP),
            (WORKDIR, Path("/home/u/Drive/.backups")),
            (Path("state"), BACKUP),
            (WORKDIR, Path("backups")),
        ],
    )
    def test_state_and_backups_stay_outside_the_folder(
        self, workdir: Path, backup: Path
    ) -> None:
        with pytest.raises(ValueError, match=r"overlaps|absolute"):
            build(workdir=workdir, backup=backup)

    def test_relative_local_folder_is_refused(self) -> None:
        with pytest.raises(ValueError, match="absolute"):
            build(Path("Drive"))

    def test_remote_path_cannot_climb(self) -> None:
        with pytest.raises(ValueError):
            build(remote=PurePosixPath("/a/../../b"))

    def test_too_long_paths_are_refused_before_running(self) -> None:
        deep_local = Path("/home/u/" + "/".join(["folder"] * 15))
        deep_remote = PurePosixPath("/" + "/".join(["Projects"] * 13))
        with pytest.raises(ValueError, match="too long"):
            build(deep_local, deep_remote)


class TestStateNameLimit:
    def test_usual_paths_fit(self) -> None:
        assert paths_fit_state_names("/home/marius/GoogleDrive", "gdrive:/")

    def test_limit_is_on_bytes_of_both_paths(self) -> None:
        # 255 - 32 (suffix room) - 2 (the "..") = 221 bytes for both paths.
        assert paths_fit_state_names("/" + "a" * 110, "g" * 110)
        assert not paths_fit_state_names("/" + "a" * 110, "g" * 111)

    def test_multibyte_names_count_as_bytes(self) -> None:
        # 162 characters, but 1 + 120 + 101 = 222 bytes: one too many.
        assert paths_fit_state_names("/" + "ă" * 60, "g" * 100)
        assert not paths_fit_state_names("/" + "ă" * 60, "g" * 101)
