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

Each can delete or overwrite data, or log the account out. ``--force`` and
``--resync``/``--resync-auth`` are only produced by
:meth:`OneDriveCommandBuilder.sync_once` for runs the user confirmed (D23,
D28); the others are never produced.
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

    def sync_once(
        self,
        config_dir: Path,
        *,
        dry_run: bool = False,
        force: bool = False,
        resync: bool = False,
    ) -> ProcessSpec:
        """One synchronization, then exit.

        With ``dry_run`` the client only reports what it would do, without
        downloading, uploading or deleting anything. With ``force`` it
        carries out deletions above ``classify_as_big_delete``: only for a
        single run the user confirmed after one stopped there (D23). With
        ``resync`` the client rebuilds its database from both sides: only for
        a full comparison the user confirmed (D28). ``--resync-auth`` is that
        confirmation: the client would otherwise wait for an answer on a
        terminal nobody sees.
        """
        if dry_run and force:
            raise ValueError("A dry run is never forced")
        if force and resync:
            raise ValueError("--force and --resync cannot be used together")
        arguments = ["--sync", "--verbose"]
        if dry_run:
            arguments.append("--dry-run")
        if force:
            arguments.append("--force")
        if resync:
            arguments += ["--resync", "--resync-auth"]
        return self._spec(config_dir, arguments, allow_force=force, allow_resync=resync)

    def monitor(self, config_dir: Path) -> ProcessSpec:
        """Keep running and synchronize whenever something changes.

        The client's own desktop notifications are disabled: the application
        shows its own, so the user does not get every message twice.
        """
        return self._spec(
            config_dir, ["--monitor", "--verbose", "--disable-notifications"]
        )

    def sync_status(self, config_dir: Path) -> ProcessSpec:
        """Read-only check of whether local and online data are in sync."""
        return self._spec(config_dir, ["--display-sync-status"])

    def display_quota(self, config_dir: Path) -> ProcessSpec:
        """The account's storage figures. Changes nothing; refused by the
        client (its database is locked) while another of its runs is going."""
        return self._spec(config_dir, ["--display-quota"])

    def display_config(self, config_dir: Path) -> ProcessSpec:
        """Show the configuration the client will use. Changes nothing."""
        return self._spec(config_dir, ["--display-config"])

    def authorize(
        self, config_dir: Path, url_file: Path, response_file: Path
    ) -> ProcessSpec:
        """Sign in through files instead of an interactive terminal prompt.

        The client writes the Microsoft sign-in address to ``url_file`` and
        waits until ``response_file`` appears with the address the browser
        was redirected to. No synchronization is requested, so the client
        exits once the login token is saved in ``config_dir``.

        Raises:
            ValueError: A path is relative or contains ':', which the client
                uses to separate the two file names.
        """
        for path in (url_file, response_file):
            if not path.is_absolute():
                raise ValueError(f"Sign-in file path must be absolute: {path}")
            if ":" in str(path):
                raise ValueError(f"Sign-in file path must not contain ':': {path}")
        return self._spec(
            config_dir,
            [
                "--disable-notifications",
                "--auth-files",
                f"{url_file}:{response_file}",
            ],
        )

    def _spec(
        self,
        config_dir: Path,
        arguments: list[str],
        *,
        allow_force: bool = False,
        allow_resync: bool = False,
    ) -> ProcessSpec:
        if not config_dir.is_absolute():
            raise ValueError(f"Configuration directory must be absolute: {config_dir}")
        all_arguments = ("--confdir", str(config_dir), *arguments)
        # A last line of defence: no code path here may ever emit these.
        # Not an assert, which Python drops when run with -O.
        # Only a confirmed run past the deletion limit may carry --force,
        # and only a confirmed full comparison --resync.
        allowed = {"--force"} if allow_force else set()
        if allow_resync:
            allowed |= {"--resync", "--resync-auth"}
        forbidden = FORBIDDEN_OPTIONS - allowed
        if forbidden.intersection(all_arguments):
            raise RuntimeError("Refusing to build a destructive OneDrive command")
        return ProcessSpec(program=self._executable, arguments=all_arguments)
