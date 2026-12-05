"""Report availability of the external synchronization engines."""

from collections.abc import Sequence

from cloudsync_gui.domain.models import EngineInfo
from cloudsync_gui.infrastructure.providers.google_drive.detection import detect_rclone
from cloudsync_gui.infrastructure.providers.onedrive.detection import (
    detect_onedrive_client,
)


def describe(service: str, info: EngineInfo) -> str:
    """Explain whether a service's engine can be used and why."""
    if not info.installed:
        return f"{service}: {info.name} not found on PATH."
    if info.usable:
        return f"{service}: {info.name} {info.version or '(version unknown)'} OK."
    if info.unsupported_reason:
        return f"{service}: {info.unsupported_reason}"
    if info.version is None:
        return f"{service}: {info.name} version could not be determined."
    return (
        f"{service}: {info.name} {info.version} is unsupported; "
        f"version {info.minimum_version} or newer is required."
    )


def report(engines: Sequence[tuple[str, EngineInfo]]) -> int:
    """Print every result; return nonzero when any engine is unusable."""
    for service, info in engines:
        print(describe(service, info))
    print("Only the engine for the service you use is required.")
    return int(any(not info.usable for _, info in engines))


def main() -> int:
    return report(
        [
            ("OneDrive", detect_onedrive_client().info),
            ("Google Drive", detect_rclone().info),
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
