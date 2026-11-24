"""Builds the exact command lines used to run the OneDrive client."""

from pathlib import Path

from cloudsync_gui.infrastructure.processes import ProcessSpec

FORBIDDEN_OPTIONS = frozenset(
    {
        "--resync",
        "--resync-auth",
        "--force",
        "--cleanup-local-files",
        "--logout",
        "--remove-source-files",
        "--remove-source-folders",
        "--mirror-local-state",
    }
)
"""Options this builder never produces.

Each can delete or overwrite data, or log the account out. They will only
be added later, behind explicit user confirmation (FR-07).
"""


class OneDriveCommandBuilder:
    """Turns an intent ("sync once", "monitor") into a ``ProcessSpec``.

    Every command names the account's own ``--confdir``, so the client
    never falls back to its default ``~/.config/onedrive``.
    """

    def __init__(self, executable: Path) -> None:
        if not executable.is_absolute():
            raise ValueError(f"Executable path must be absolute: {executable}")
        self._executable = executable

    def sync_once(self, config_dir: Path, *, dry_run: bool = False) -> ProcessSpec:
        """One synchronization, then exit.

        With ``dry_run`` the client only reports what it would do, without
        downloading, uploading or deleting anything.
        """
        arguments = ["--sync", "--verbose"]
        if dry_run:
            arguments.append("--dry-run")
        return self._spec(config_dir, arguments)

    def monitor(self, config_dir: Path) -> ProcessSpec:
        """Keep running and synchronize whenever something changes.

        The client's own desktop notifications are disabled: the application
        shows its own, so the user does not get every message twice.
        """
        return self._spec(config_dir, ["--monitor", "--disable-notifications"])

    def sync_status(self, config_dir: Path) -> ProcessSpec:
        """Read-only check of whether local and online data are in sync."""
        return self._spec(config_dir, ["--display-sync-status"])

    def display_config(self, config_dir: Path) -> ProcessSpec:
        """Show the configuration the client will use. Changes nothing."""
        return self._spec(config_dir, ["--display-config"])

    def _spec(self, config_dir: Path, arguments: list[str]) -> ProcessSpec:
        if not config_dir.is_absolute():
            raise ValueError(f"Configuration directory must be absolute: {config_dir}")
        all_arguments = ("--confdir", str(config_dir), *arguments)
        # A last line of defence: no code path here may ever emit these.
        # Not an assert, which Python drops when run with -O.
        if FORBIDDEN_OPTIONS.intersection(all_arguments):
            raise RuntimeError("Refusing to build a destructive OneDrive command")
        return ProcessSpec(program=self._executable, arguments=all_arguments)
