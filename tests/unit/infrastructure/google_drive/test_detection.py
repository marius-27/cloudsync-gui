"""Detecting rclone and checking its capabilities."""

from pathlib import Path

from cloudsync_gui.infrastructure.providers.google_drive import (
    REQUIRED_BISYNC_OPTIONS,
    RcloneCapabilities,
    detect_rclone,
    probe_capabilities,
)
from cloudsync_gui.infrastructure.providers.google_drive.capabilities import HelpReader

RCLONE = Path("/usr/bin/rclone")
CAPABLE = RcloneCapabilities(has_drive_backend=True, missing_bisync_options=())

BACKENDS = """All rclone backends:

  local        Local Disk
  drive        Google Drive
  dropbox      Dropbox
"""
FULL_BISYNC_HELP = " ".join(f"{option} string" for option in REQUIRED_BISYNC_OPTIONS)


def reader(backends: str, bisync: str) -> HelpReader:
    """A fake ``rclone`` that answers the two help commands it is asked."""

    def read(_program: Path, arguments: tuple[str, ...]) -> str | None:
        return backends if arguments[0] == "help" else bisync

    return read


def test_missing_rclone() -> None:
    detection = detect_rclone(locate=lambda _name: None)
    assert detection.executable is None
    assert not detection.info.usable


def test_capable_rclone_is_usable() -> None:
    detection = detect_rclone(
        locate=lambda _name: RCLONE,
        read_version=lambda _path: "rclone v1.76.0",
        probe=lambda _path: CAPABLE,
    )
    assert detection.info.usable
    assert detection.info.version == "v1.76.0"
    assert detection.info.minimum_version == "v1.66.0"


def test_old_rclone_is_not_probed_and_unsupported() -> None:
    probed: list[Path] = []
    detection = detect_rclone(
        locate=lambda _name: RCLONE,
        read_version=lambda _path: "rclone v1.60.1",
        probe=lambda path: probed.append(path) or CAPABLE,  # type: ignore[func-returns-value]
    )
    assert not detection.info.supported
    assert detection.info.unsupported_reason is None
    assert probed == []


def test_new_rclone_without_drive_explains_why() -> None:
    detection = detect_rclone(
        locate=lambda _name: RCLONE,
        read_version=lambda _path: "rclone v1.76.0",
        probe=lambda _path: RcloneCapabilities(
            has_drive_backend=False, missing_bisync_options=()
        ),
    )
    assert not detection.info.usable
    assert detection.info.unsupported_reason == (
        "This rclone build has no Google Drive backend."
    )


class TestProbe:
    def test_complete_build(self) -> None:
        capabilities = probe_capabilities(
            RCLONE, read=reader(BACKENDS, FULL_BISYNC_HELP)
        )
        assert capabilities == CAPABLE
        assert capabilities.problem is None

    def test_drive_must_be_a_backend_name_not_just_text(self) -> None:
        capabilities = probe_capabilities(
            RCLONE,
            read=reader(
                "  googlephotos  Google Photos (not drive)\n", FULL_BISYNC_HELP
            ),
        )
        assert not capabilities.has_drive_backend

    def test_lists_missing_bisync_options(self) -> None:
        capabilities = probe_capabilities(
            RCLONE, read=reader(BACKENDS, "--resync, --dry-run --workdir string")
        )
        assert "--check-access" in capabilities.missing_bisync_options
        assert "--resync" not in capabilities.missing_bisync_options
        assert capabilities.problem is not None
        assert "--max-delete" in capabilities.problem

    def test_failed_help_means_nothing_available(self) -> None:
        capabilities = probe_capabilities(RCLONE, read=lambda _p, _a: None)
        assert not capabilities.has_drive_backend
        assert capabilities.missing_bisync_options == REQUIRED_BISYNC_OPTIONS
