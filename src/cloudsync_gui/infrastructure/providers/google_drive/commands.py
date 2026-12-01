"""Builds the exact rclone command lines used for Google Drive."""

import base64
import json
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models import Secret, paths_overlap
from cloudsync_gui.infrastructure.processes import ProcessSpec
from cloudsync_gui.infrastructure.providers.google_drive.bisync import (
    ACCESS_CHECK_FILE,
    RESYNC_MODE,
    BisyncPolicy,
    paths_fit_state_names,
)
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    REMOTE_NAME,
    DriveSettings,
    RcloneAccountFiles,
)

FORBIDDEN_SUBCOMMANDS = frozenset(
    {
        "sync",
        "move",
        "moveto",
        "delete",
        "deletefile",
        "purge",
        "rmdir",
        "rmdirs",
        "dedupe",
        "cleanup",
    }
)
"""rclone commands this builder never produces.

``sync`` makes the destination match the source by deleting files,
``cleanup`` empties the Google Drive trash, ``dedupe`` deletes duplicates,
and the rest remove or move data directly.
"""

FORBIDDEN_OPTIONS = frozenset({"--resync", "--force", "--drive-use-trash=false"})
"""Options that skip bisync's safety checks or delete without the trash."""

GLOBAL_OPTIONS: tuple[str, ...] = ("--ask-password=false", "--color=NEVER")
"""Added to every command.

rclone asks for a password on the terminal if a configuration is encrypted;
from a GUI nobody would see the question and the process would wait forever.
Colours are off: v1.76.0 writes ANSI codes into bisync's messages even when
its output is not a terminal, which would end up in errors and logs.
"""

TRANSFER_LOG_OPTIONS: tuple[str, ...] = (
    "-v",
    "--stats-log-level",
    "NOTICE",
    "--stats",
    "2s",
)
"""Added to transfers only (stage 16): rclone v1.76.0 then names each file
it copied or deleted (INFO) and prints a statistics block (NOTICE) every
two seconds and at the end: the progress and the final statistics are read
from them. Listings stay quiet."""

CLIENT_ID_VARIABLE = "RCLONE_DRIVE_CLIENT_ID"
CLIENT_SECRET_VARIABLE = "RCLONE_DRIVE_CLIENT_SECRET"
"""The user's own OAuth client reaches ``rclone authorize`` through the
environment, readable only by the user (verified with v1.76.0: the client
ID given this way is the one sent to Google)."""

CONFIG_PASSWORD_VARIABLE = "RCLONE_CONFIG_PASS"
"""How rclone receives the configuration password: through the environment,
readable only by the user, never on the command line."""

ISOLATED_ENVIRONMENT_PREFIXES = ("RCLONE_",)
"""rclone reads any ``RCLONE_*`` variable as an option, and
``RCLONE_CONFIG_GDRIVE_TYPE=local`` would even turn the account's remote
into a local folder (verified with v1.76.0). None are inherited."""


def _filter_from(filters_file: Path | None) -> tuple[str, ...]:
    """Only the chosen folders, for ``rclone copy`` (D29)."""
    if filters_file is None:
        return ()
    if not filters_file.is_absolute():
        raise ValueError(f"The filters file must be absolute: {filters_file}")
    return ("--filter-from", str(filters_file))


def remote_spec(remote_path: PurePosixPath) -> str:
    """``gdrive:/Documents`` style address of a folder on the account's drive.

    Raises:
        ValueError: The path is relative or tries to climb with ``..``.
    """
    if not remote_path.is_absolute() or ".." in remote_path.parts:
        raise ValueError(f"Remote path must be absolute, without '..': {remote_path}")
    return f"{REMOTE_NAME}:{remote_path}"


def authorization_blob(settings: DriveSettings) -> str:
    """The options ``rclone authorize`` signs in with, as base64url JSON.

    This is the format ``rclone config`` itself hands to ``authorize``. Only
    the scope travels in it, so Google is asked for exactly the access the
    account will use (read-only for download-only accounts). The OAuth
    client never does: the blob is a command-line argument, which every
    user of the computer can read in /proc.
    """
    raw = json.dumps({"scope": settings.scope.value}, separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


class GoogleDriveCommandBuilder:
    """Turns an intent into a ``ProcessSpec`` for one account's rclone config.

    Every command names the account's own ``--config`` file and
    ``--cache-dir``, and runs without the user's ``RCLONE_*`` variables, so
    rclone never falls back to ``~/.config/rclone`` or ``~/.cache/rclone``
    and nothing outside the account can change what it does.
    """

    def __init__(self, executable: Path) -> None:
        if not executable.is_absolute():
            raise ValueError(f"Executable path must be absolute: {executable}")
        self._executable = executable

    def about(self, files: RcloneAccountFiles) -> ProcessSpec:
        """Storage quota and usage, as JSON on standard output."""
        return self._spec(files, ["about", f"{REMOTE_NAME}:", "--json"])

    def list_folders(
        self, files: RcloneAccountFiles, remote_path: PurePosixPath
    ) -> ProcessSpec:
        """The folders directly inside ``remote_path``, as JSON.

        Used to let the user pick which Drive folder to synchronize. Only
        one level is read, and file times and types are skipped, to stay fast.
        """
        return self._spec(
            files,
            [
                "lsjson",
                remote_spec(remote_path),
                "--dirs-only",
                "--max-depth",
                "1",
                "--no-modtime",
                "--no-mimetype",
            ],
        )

    def export_formats(self, files: RcloneAccountFiles) -> ProcessSpec:
        """The export formats Google offers per native type, as JSON (D31).

        Read-only: the same table rclone fetches before exporting anything.
        """
        return self._spec(files, ["backend", "exportformats", f"{REMOTE_NAME}:"])

    def list_everything(
        self,
        files: RcloneAccountFiles,
        remote_path: PurePosixPath,
        filter_rules: tuple[str, ...] = (),
    ) -> ProcessSpec:
        """Every item under ``remote_path``, recursively, as JSON (D31).

        Native Google documents are listed whether or not they can be
        exported, with their own type. The rules are given one by one, so a
        check never rewrites the filter file a running bisync reads; they
        only select folders, which match the same with or without a
        document's export extension.
        """
        filters: list[str] = []
        for rule in filter_rules:
            filters += ["--filter", rule]
        return self._spec(
            files,
            [
                "lsjson",
                remote_spec(remote_path),
                "--recursive",
                "--no-modtime",
                "--drive-show-all-gdocs",
                *filters,
            ],
        )

    def download(
        self,
        files: RcloneAccountFiles,
        remote_path: PurePosixPath,
        local_path: Path,
        backup_dir: Path,
        *,
        filters_file: Path | None = None,
    ) -> ProcessSpec:
        """Bring the Drive folder's files into the local folder.

        ``rclone copy`` adds and updates files but never deletes any: a file
        removed online stays on the computer. A local file that differs from
        the online one is replaced, after being moved into ``backup_dir``
        (D13), so no local version is ever lost.

        Raises:
            ValueError: A path is relative, or ``backup_dir`` overlaps the
                local folder (rclone would refuse, and backups would end
                up among the synchronized files).
        """
        for path in (local_path, backup_dir):
            if not path.is_absolute():
                raise ValueError(f"Local paths must be absolute: {path}")
        if paths_overlap(local_path, backup_dir):
            raise ValueError(
                f"The backup folder {backup_dir} overlaps the local folder"
            )
        return self._spec(
            files,
            [
                "copy",
                remote_spec(remote_path),
                str(local_path),
                "--backup-dir",
                str(backup_dir),
                *_filter_from(filters_file),
            ],
            transfer=True,
        )

    def upload(
        self,
        files: RcloneAccountFiles,
        local_path: Path,
        remote_path: PurePosixPath,
        *,
        filters_file: Path | None = None,
    ) -> ProcessSpec:
        """Send the local folder's files to the Drive folder.

        ``rclone copy`` adds and updates files online but never deletes or
        trashes any: a file removed locally stays in Drive. A Drive file that
        differs from the local one is updated in place, so Google Drive keeps
        the previous content in the file's version history (D14).

        Raises:
            ValueError: The local path is relative, or the remote path is
                not absolute or climbs with ``..``.
        """
        if not local_path.is_absolute():
            raise ValueError(f"Local paths must be absolute: {local_path}")
        return self._spec(
            files,
            [
                "copy",
                str(local_path),
                remote_spec(remote_path),
                *_filter_from(filters_file),
            ],
            transfer=True,
        )

    def bisync(
        self,
        files: RcloneAccountFiles,
        local_path: Path,
        remote_path: PurePosixPath,
        *,
        workdir: Path,
        local_backup_dir: Path,
        policy: BisyncPolicy | None = None,
        check_access: bool = False,
        force: bool = False,
        filters_file: Path | None = None,
    ) -> ProcessSpec:
        """Synchronize the local and the Drive folder in both directions.

        A regular (incremental) run: it needs the listings of an earlier
        run in ``workdir`` and stops without changing anything if there are
        none. ``--resync`` is never added here, and ``--force`` only with
        ``force``: a single run the user confirmed after one stopped at the
        deletion limit (D23). It bypasses only ``--max-delete``; the check
        file is still checked.

        Local files that bisync replaces or deletes are moved into
        ``local_backup_dir`` (as for downloads, D13). Online, a replaced
        file keeps its old content in Drive's version history and a deleted
        one goes to the Drive trash (D14), so no online backup folder is used.

        With ``check_access`` bisync first checks that the check file is
        on both sides, and stops otherwise (see ``ACCESS_CHECK_FILE``).

        Raises:
            ValueError: A path is relative; the state or backup folder
                overlaps the local folder (it would be synchronized too);
                or the paths are too long for bisync's state file names.
        """
        arguments = self._bisync_arguments(
            local_path, remote_path, workdir, local_backup_dir, policy, filters_file
        )
        if check_access:
            arguments += ["--check-access", "--check-filename", ACCESS_CHECK_FILE]
        if force:
            arguments.append("--force")
        return self._spec(files, arguments, allow_force=force, transfer=True)

    def reconcile(
        self,
        files: RcloneAccountFiles,
        local_path: Path,
        remote_path: PurePosixPath,
        *,
        workdir: Path,
        local_backup_dir: Path,
        policy: BisyncPolicy | None = None,
        filters_file: Path | None = None,
    ) -> ProcessSpec:
        """The initial reconciliation: ``bisync --resync`` (D15).

        Merges both folders without deleting anything: a file found on one
        side only is copied to the other, and where both differ the newer
        version wins. Only ever built for a run the user has confirmed; the
        same paths are checked as for :meth:`bisync`.

        Raises:
            ValueError: As for :meth:`bisync`.
        """
        arguments = self._bisync_arguments(
            local_path, remote_path, workdir, local_backup_dir, policy, filters_file
        )
        return self._spec(
            files,
            [*arguments, "--resync", "--resync-mode", RESYNC_MODE],
            allow_resync=True,
            transfer=True,
        )

    @staticmethod
    def _bisync_arguments(
        local_path: Path,
        remote_path: PurePosixPath,
        workdir: Path,
        local_backup_dir: Path,
        policy: BisyncPolicy | None,
        filters_file: Path | None = None,
    ) -> list[str]:
        for path in (local_path, workdir, local_backup_dir, filters_file):
            if path is not None and not path.is_absolute():
                raise ValueError(f"Local paths must be absolute: {path}")
        for name, path in (("state", workdir), ("backup", local_backup_dir)):
            if paths_overlap(local_path, path):
                raise ValueError(f"The {name} folder {path} overlaps the local folder")
        remote = remote_spec(remote_path)
        if not paths_fit_state_names(str(local_path), remote):
            raise ValueError(
                "The local and Drive folder paths are too long together for "
                "two-way synchronization; choose folders with shorter paths."
            )
        return [
            "bisync",
            str(local_path),
            remote,
            "--workdir",
            str(workdir),
            "--backup-dir1",
            str(local_backup_dir),
            *(policy or BisyncPolicy()).options(),
            # Only the chosen folders (D29). Changed rules need a --resync,
            # which bisync demands by itself and only a reconciliation passes.
            *(() if filters_file is None else ("--filters-file", str(filters_file))),
        ]

    def authorize(
        self, files: RcloneAccountFiles, settings: DriveSettings
    ) -> ProcessSpec:
        """Sign in to Google in the browser and print the resulting token.

        rclone serves a page on http://127.0.0.1:53682 that forwards to
        Google and receives the answer, so nothing has to be pasted. The
        browser is opened by the application, not by rclone, so the user
        sees the link and can copy it if no browser opens.
        """
        environment: dict[str, str] = {}
        secrets: dict[str, Secret] = {}
        if settings.client_id is not None and settings.client_secret is not None:
            environment[CLIENT_ID_VARIABLE] = settings.client_id
            secrets[CLIENT_SECRET_VARIABLE] = Secret(settings.client_secret)
        return self._spec(
            files,
            [
                "authorize",
                "drive",
                authorization_blob(settings),
                "--auth-no-open-browser",
            ],
            environment=environment,
            secret_environment=secrets,
        )

    def _spec(
        self,
        files: RcloneAccountFiles,
        arguments: list[str],
        *,
        environment: dict[str, str] | None = None,
        secret_environment: dict[str, Secret] | None = None,
        allow_resync: bool = False,
        allow_force: bool = False,
        transfer: bool = False,
    ) -> ProcessSpec:
        for path in (files.config_file, files.cache_dir):
            if not path.is_absolute():
                raise ValueError(f"rclone paths must be absolute: {path}")
        all_arguments = (
            "--config",
            str(files.config_file),
            "--cache-dir",
            str(files.cache_dir),
            *GLOBAL_OPTIONS,
            # Global flags may come before the command; files to copy and
            # options after it keep their places.
            *(TRANSFER_LOG_OPTIONS if transfer else ()),
            *arguments,
        )
        # A last line of defence: no code path here may ever emit these.
        # Only the confirmed initial reconciliation may carry --resync, and
        # only a confirmed run past the deletion limit --force.
        allowed = {"--resync"} if allow_resync else set()
        if allow_force:
            allowed.add("--force")
        forbidden = FORBIDDEN_OPTIONS - allowed
        if FORBIDDEN_SUBCOMMANDS.intersection(arguments) or forbidden.intersection(
            arguments
        ):
            raise RuntimeError("Refusing to build a destructive rclone command")
        secrets = dict(secret_environment or {})
        if files.config_password is not None:
            secrets[CONFIG_PASSWORD_VARIABLE] = files.config_password
        return ProcessSpec(
            program=self._executable,
            arguments=all_arguments,
            environment=environment or {},
            secret_environment=secrets,
            removed_environment_prefixes=ISOLATED_ENVIRONMENT_PREFIXES,
        )
