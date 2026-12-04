"""Copies of the application's settings and synchronization state (D22).

A backup is taken before every risky change: an initial reconciliation, a
change of direction, interval or deletion limit, the removal of an account
and the saving of a new one. It holds what is needed to undo such a change:

* ``accounts.toml``, the list of accounts;
* each OneDrive account's ``config`` and its two-way marker;
* each Google account's ``rclone.conf``, only while it is encrypted;
* each Google account's bisync listings and reconciliation marker;
* ``folders-with-files.json``, used to notice emptied folders.

Sign-in tokens are left out on purpose: the OneDrive ``refresh_token`` and
an unencrypted ``rclone.conf`` hold them in plain text, and a copy of a
secret is one more place it can leak from. After a restore the user signs
in again where needed. The OneDrive client's ``items.sqlite3`` is left out
too: the client rebuilds it by scanning. Where it is missing, a two-way
account's next run merges both sides again, so it is confirmed first (D36).

Backups live in ``$XDG_STATE_HOME/cloudsync-gui/config-backups``, one
directory per backup (0700, files 0600), and only the newest
:data:`KEPT_BACKUPS` are kept. They are small settings files, never the
user's documents (those are in the separate ``backups`` folder, D13, which
is never cleaned up).
"""

import errno
import hashlib
import json
import logging
import os
import re
import shutil
import stat
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.application.errors import ConfigurationBackupError
from cloudsync_gui.infrastructure.locations import APPLICATION_DIRECTORY_NAME
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_bytes,
)
from cloudsync_gui.infrastructure.providers.google_drive.encryption import (
    is_encrypted,
)

_log = logging.getLogger(__name__)

BACKUPS_DIRECTORY_NAME = "config-backups"
KEPT_BACKUPS = 10
MANIFEST_NAME = "backup.json"
MANIFEST_VERSION = 1

CONFIG_PART = "config"
"""Inside a backup, what came from ``$XDG_CONFIG_HOME/cloudsync-gui``."""
STATE_PART = "state"
"""Inside a backup, what came from ``$XDG_STATE_HOME/cloudsync-gui``."""

ACCOUNTS_FILE = "accounts.toml"
FOLDER_HISTORY_FILE = "folders-with-files.json"
ONEDRIVE_FILES = ("config", "cloudsync-two-way-ready")
RCLONE_CONFIG_FILE = "rclone.conf"
BISYNC_DIRECTORY = "bisync"
BISYNC_LOCK_SUFFIX = ".lck"

_SAFE_ACCOUNT_ID = re.compile(r"[A-Za-z0-9_-]+")
_BACKUP_NAME = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_\d{6}(-\d+)?")
_PARTIAL_SUFFIX = ".partial"


def _xdg_dir(variable: str, fallback: Path) -> Path:
    value = os.environ.get(variable, "")
    return Path(value) if value and Path(value).is_absolute() else fallback


def default_config_root() -> Path:
    """``$XDG_CONFIG_HOME/cloudsync-gui``."""
    home = Path.home()
    return _xdg_dir("XDG_CONFIG_HOME", home / ".config") / APPLICATION_DIRECTORY_NAME


def default_state_root() -> Path:
    """``$XDG_STATE_HOME/cloudsync-gui``."""
    home = Path.home()
    return (
        _xdg_dir("XDG_STATE_HOME", home / ".local" / "state")
        / APPLICATION_DIRECTORY_NAME
    )


def default_backups_root() -> Path:
    """``$XDG_STATE_HOME/cloudsync-gui/config-backups``."""
    return default_state_root() / BACKUPS_DIRECTORY_NAME


@dataclass(frozen=True, slots=True)
class ConfigBackup:
    """One backup: when and why it was taken, and the files it holds."""

    path: Path
    created_at: datetime
    reason: str
    files: dict[str, str]
    """Path inside the backup (``config/...`` or ``state/...``) -> SHA-256."""

    @property
    def name(self) -> str:
        return self.path.name


def _read_regular_file(path: Path) -> bytes | None:
    """The file's bytes, or None if it is missing, a link or not a file."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError, NotADirectoryError:
        return None
    except OSError as error:
        if error.errno == errno.ELOOP:  # A symbolic link, never followed.
            return None
        raise
    with os.fdopen(descriptor, "rb") as file:
        if not stat.S_ISREG(os.fstat(file.fileno()).st_mode):
            return None
        return file.read()


def _real_directories(parent: Path) -> Iterator[Path]:
    """Sub-directories named like account ids; links are never followed."""
    try:
        entries = sorted(parent.iterdir())
    except FileNotFoundError, NotADirectoryError:
        return
    for entry in entries:
        if (
            _SAFE_ACCOUNT_ID.fullmatch(entry.name)
            and entry.is_dir()
            and not entry.is_symlink()
        ):
            yield entry


def _is_bisync_state(path: Path) -> bool:
    """A listing or marker in a bisync working directory, not a lock or a
    temporary file being written."""
    name = path.name
    return not name.endswith(BISYNC_LOCK_SUFFIX) and not (
        name.startswith(".") and name.endswith(".tmp")
    )


class ConfigBackupStore:
    """Takes, lists, prunes and restores backups of the settings."""

    def __init__(
        self,
        config_root: Path | None = None,
        state_root: Path | None = None,
        backups_root: Path | None = None,
        *,
        keep: int = KEPT_BACKUPS,
        now: Callable[[], datetime] = lambda: datetime.now().astimezone(),
    ) -> None:
        self._config_root = config_root or default_config_root()
        self._state_root = state_root or default_state_root()
        self._backups_root = backups_root or (self._state_root / BACKUPS_DIRECTORY_NAME)
        for root in (self._config_root, self._state_root, self._backups_root):
            if not root.is_absolute():
                raise ValueError(f"Root directories must be absolute: {root}")
        if keep < 1:
            raise ValueError("At least one backup must be kept")
        self._keep = keep
        self._now = now

    @property
    def root(self) -> Path:
        return self._backups_root

    # -- what is backed up ------------------------------------------------

    def _sources(self) -> dict[str, Path]:
        """Every file to back up: path inside the backup -> live path."""
        config, state = self._config_root, self._state_root
        sources = {
            f"{CONFIG_PART}/{ACCOUNTS_FILE}": config / ACCOUNTS_FILE,
            f"{STATE_PART}/{FOLDER_HISTORY_FILE}": state / FOLDER_HISTORY_FILE,
        }
        for account in _real_directories(config / "onedrive"):
            for name in ONEDRIVE_FILES:
                sources[f"{CONFIG_PART}/onedrive/{account.name}/{name}"] = (
                    account / name
                )
        for account in _real_directories(config / "rclone"):
            sources[f"{CONFIG_PART}/rclone/{account.name}/{RCLONE_CONFIG_FILE}"] = (
                account / RCLONE_CONFIG_FILE
            )
        conflicts = state / "conflicts"
        if conflicts.is_dir() and not conflicts.is_symlink():
            for file in sorted(conflicts.glob("*.json")):
                sources[f"{STATE_PART}/conflicts/{file.name}"] = file
        for account in _real_directories(state / "rclone"):
            workdir = account / BISYNC_DIRECTORY
            if workdir.is_symlink() or not workdir.is_dir():
                continue
            for file in sorted(workdir.iterdir()):
                if _is_bisync_state(file):
                    key = f"{STATE_PART}/rclone/{account.name}/{BISYNC_DIRECTORY}"
                    sources[f"{key}/{file.name}"] = file
        return sources

    def _collect(self) -> dict[str, bytes]:
        """The current content of every file to back up."""
        contents: dict[str, bytes] = {}
        for key, path in self._sources().items():
            data = _read_regular_file(path)
            if data is None:
                continue
            if key.endswith(f"/{RCLONE_CONFIG_FILE}") and not is_encrypted(
                data.decode("utf-8", errors="replace")
            ):
                # Without a keyring the file holds the token in plain text.
                _log.info("Not backing up %s: it is not encrypted", path)
                continue
            contents[key] = data
        return contents

    def _live_path(self, key: str) -> Path:
        """Where a file inside a backup belongs; refuses anything that
        could point outside the application's own directories."""
        parts = PurePosixPath(key).parts
        if (
            len(parts) < 2
            or parts[0] not in (CONFIG_PART, STATE_PART)
            or any(part in ("", ".", "..") for part in parts)
            or parts[1] == BACKUPS_DIRECTORY_NAME
        ):
            raise ConfigurationBackupError(f"Unexpected file in a backup: {key}")
        root = self._config_root if parts[0] == CONFIG_PART else self._state_root
        return root.joinpath(*parts[1:])

    # -- taking backups -----------------------------------------------------

    def back_up(self, reason: str) -> Path | None:
        """Save a copy of the current settings and return its directory.

        Nothing is written when there is nothing to save yet, or when the
        settings are unchanged since the newest backup (that one is then
        returned): ten copies of the same settings would push out the
        backups worth having. Older backups beyond the newest
        :data:`KEPT_BACKUPS` are deleted afterwards.

        Raises:
            ConfigurationBackupError: The backup could not be written; any
                partial copy is removed.
        """
        try:
            contents = self._collect()
        except OSError as error:
            raise ConfigurationBackupError(
                f"The settings could not be read for a backup: {error}"
            ) from error
        if not contents:
            return None
        digests = {key: _sha256(data) for key, data in contents.items()}
        newest = next(iter(self.backups()), None)
        if newest is not None and newest.files == digests:
            _log.info("Settings unchanged since backup %s (%s)", newest.name, reason)
            return newest.path

        created_at = self._now()
        partial: Path | None = None
        try:
            make_private_directory(self._backups_root, private_from=self._backups_root)
            final = self._free_name(created_at)
            partial = final.with_name(final.name + _PARTIAL_SUFFIX)
            if partial.exists() or partial.is_symlink():
                _remove_tree(partial)
            partial.mkdir(mode=0o700)
            for key, data in contents.items():
                target = partial.joinpath(*PurePosixPath(key).parts)
                make_private_directory(target.parent, private_from=partial)
                write_private_bytes(target, data)
            manifest = {
                "version": MANIFEST_VERSION,
                "reason": reason,
                "created_at": created_at.isoformat(),
                "files": digests,
            }
            write_private_bytes(
                partial / MANIFEST_NAME,
                (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(),
            )
            # Complete or absent: a crash leaves only a ".partial" folder,
            # which is never listed or restored.
            partial.rename(final)
        except (OSError, ValueError) as error:
            if partial is not None:
                _remove_tree(partial)
            raise ConfigurationBackupError(
                f"The settings could not be backed up to {self._backups_root}: {error}"
            ) from error
        _log.info("Settings backed up to %s (%s)", final, reason)
        self._prune()
        return final

    def _free_name(self, created_at: datetime) -> Path:
        base = created_at.strftime("%Y-%m-%d_%H-%M-%S_%f")
        candidate = self._backups_root / base
        number = 2
        while candidate.exists() or candidate.is_symlink():
            candidate = self._backups_root / f"{base}-{number}"
            number += 1
        return candidate

    def _prune(self) -> None:
        """Delete the oldest backups beyond the number kept, and partial
        ones left by a crash. A failure here never fails the backup."""
        try:
            entries = list(self._backups_root.iterdir())
        except OSError as error:
            _log.warning("Could not list %s: %s", self._backups_root, error)
            return
        for entry in entries:
            if entry.name.endswith(_PARTIAL_SUFFIX):
                _remove_tree(entry)
        for old in self.backups()[self._keep :]:
            _remove_tree(old.path)
            _log.info("Deleted old settings backup %s", old.name)

    # -- reading backups ----------------------------------------------------

    def backups(self) -> list[ConfigBackup]:
        """Every complete backup, newest first. Damaged ones are skipped."""
        try:
            entries = list(self._backups_root.iterdir())
        except OSError:
            return []
        found = []
        for entry in entries:
            if not _BACKUP_NAME.fullmatch(entry.name) or entry.is_symlink():
                continue
            backup = self._read_manifest(entry)
            if backup is not None:
                found.append(backup)
        return sorted(found, key=lambda b: (b.created_at, b.name), reverse=True)

    @staticmethod
    def _read_manifest(directory: Path) -> ConfigBackup | None:
        data = _read_regular_file(directory / MANIFEST_NAME)
        if data is None:
            return None
        try:
            manifest = json.loads(data)
            created_at = datetime.fromisoformat(manifest["created_at"])
            reason = manifest["reason"]
            files = manifest["files"]
        except (ValueError, KeyError, TypeError) as error:
            _log.warning("Ignoring damaged settings backup %s: %s", directory, error)
            return None
        if (
            manifest.get("version") != MANIFEST_VERSION
            or not isinstance(reason, str)
            or not isinstance(files, dict)
            or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in files.items()
            )
        ):
            _log.warning("Ignoring unreadable settings backup %s", directory)
            return None
        return ConfigBackup(directory, created_at, reason, files)

    # -- restoring ----------------------------------------------------------

    def restore(self, backup: ConfigBackup) -> Path | None:
        """Put the settings saved in ``backup`` back in place.

        Call it only while no account is synchronizing and before the
        settings are loaded again (in practice: at start-up). The current
        settings are backed up first, so a restore can itself be undone;
        that backup's directory is returned.

        Every file is checked against the backup's record before anything
        is changed. Each restored bisync working directory gets exactly the
        listings of the backup: newer ones left in it would describe
        another moment and turn differences into copies or deletions.
        Sign-in tokens are not in backups and are left as they are; an
        account whose sign-in has changed since is asked to reconcile again
        (its marker no longer matches), never synchronized blindly.

        Raises:
            ConfigurationBackupError: The backup is damaged or incomplete,
                the current settings could not be backed up, or a file could
                not be written.
        """
        contents: dict[str, bytes] = {}
        for key, digest in backup.files.items():
            self._live_path(key)  # validates the key before reading
            data = _read_regular_file(backup.path.joinpath(*PurePosixPath(key).parts))
            if data is None or _sha256(data) != digest:
                raise ConfigurationBackupError(
                    f"The backup {backup.name} is damaged ({key}); nothing was "
                    "restored."
                )
            contents[key] = data

        safety = self.back_up(f"before restoring the backup {backup.name}")

        workdirs = {
            self._live_path(key).parent
            for key in contents
            if PurePosixPath(key).parent.name == BISYNC_DIRECTORY
        }
        try:
            for workdir in workdirs:
                if workdir.is_dir() and not workdir.is_symlink():
                    for file in workdir.iterdir():
                        if file.is_file() and not file.is_symlink():
                            file.unlink()
            for key, data in contents.items():
                target = self._live_path(key)
                root = (
                    self._config_root
                    if key.startswith(f"{CONFIG_PART}/")
                    else self._state_root
                )
                make_private_directory(target.parent, private_from=root)
                write_private_bytes(target, data)
        except (OSError, ValueError) as error:
            raise ConfigurationBackupError(
                f"The backup {backup.name} could not be fully restored: {error}. "
                f"The settings from before are in {safety}."
            ) from error
        _log.info("Restored settings backup %s", backup.name)
        return safety


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _remove_tree(path: Path) -> None:
    """Delete a backup directory; a link is removed, never followed."""
    try:
        if path.is_symlink() or path.is_file():
            path.unlink()
        elif path.is_dir():
            shutil.rmtree(path)
    except OSError as error:
        _log.warning("Could not delete %s: %s", path, error)
