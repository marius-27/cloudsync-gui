"""The application's own rclone configuration, one file per Google account.

rclone keeps each remote's OAuth token in its configuration file and
rewrites the file whenever it refreshes the token. Giving every account its
own file means two accounts syncing at the same time can never overwrite
each other's token. The user's own ``~/.config/rclone/rclone.conf`` is never
read or written: every command passes ``--config`` with these files.
"""

import configparser
import io
import os
import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from cloudsync_gui.domain.models import AccountId

REMOTE_NAME = "gdrive"
"""The remote's name inside each account's file, e.g. ``gdrive:/Documents``."""

CONFIG_FILE_NAME = "rclone.conf"
TOKEN_KEY = "token"

_SAFE_ACCOUNT_ID = re.compile(r"[A-Za-z0-9_-]+")
_FORBIDDEN_IN_VALUES = re.compile(r"[\r\n]")


class DriveScope(StrEnum):
    """How much of the Google Drive rclone may access (Google OAuth scopes)."""

    FULL = "drive"
    """All files. Needed to synchronize files created elsewhere."""
    READ_ONLY = "drive.readonly"
    """Read all files, change nothing; for download-only accounts."""


@dataclass(frozen=True, slots=True, kw_only=True)
class DriveSettings:
    """The remote settings this application owns.

    ``client_id`` and ``client_secret`` are the user's own Google OAuth
    client. rclone's shared client is being retired during 2026, so an own
    client will be needed; without one, rclone's default is used for now.
    """

    scope: DriveScope = DriveScope.FULL
    client_id: str | None = None
    client_secret: str | None = None

    def __post_init__(self) -> None:
        for name in ("client_id", "client_secret"):
            value = getattr(self, name)
            if value is not None and (
                not value.strip() or _FORBIDDEN_IN_VALUES.search(value)
            ):
                raise ValueError(f"{name} must be non-empty and on one line")
        if (self.client_id is None) != (self.client_secret is None):
            raise ValueError("client_id and client_secret go together")

    def as_options(self) -> dict[str, str]:
        """The ``key = value`` pairs written to the remote's section."""
        options = {"type": "drive", "scope": self.scope.value}
        if self.client_id is not None and self.client_secret is not None:
            options["client_id"] = self.client_id
            options["client_secret"] = self.client_secret
        return options


def _xdg_dir(variable: str, fallback: Path) -> Path:
    value = os.environ.get(variable, "")
    return Path(value) if value and Path(value).is_absolute() else fallback


def default_config_root() -> Path:
    """``$XDG_CONFIG_HOME/cloudsync-gui/rclone``, usually under ``~/.config``."""
    return (
        _xdg_dir("XDG_CONFIG_HOME", Path.home() / ".config")
        / "cloudsync-gui"
        / "rclone"
    )


def default_state_root() -> Path:
    """``$XDG_STATE_HOME/cloudsync-gui/rclone``, usually ``~/.local/state/...``.

    bisync's listings live here rather than in rclone's cache folder: losing
    them forces a full resync, so they must not be cleaned up like a cache.
    """
    return (
        _xdg_dir("XDG_STATE_HOME", Path.home() / ".local" / "state")
        / "cloudsync-gui"
        / "rclone"
    )


def _new_parser() -> configparser.RawConfigParser:
    # Raw: no "%" interpolation, which would corrupt tokens containing "%".
    return configparser.RawConfigParser()


class RcloneConfigStore:
    """Creates and updates each account's rclone configuration file."""

    def __init__(
        self, config_root: Path | None = None, state_root: Path | None = None
    ) -> None:
        self._config_root = config_root or default_config_root()
        self._state_root = state_root or default_state_root()
        for root in (self._config_root, self._state_root):
            if not root.is_absolute():
                raise ValueError(f"Root directories must be absolute: {root}")

    def config_file(self, account_id: AccountId) -> Path:
        """The file passed to rclone as ``--config``."""
        return self._config_root / self._checked(account_id) / CONFIG_FILE_NAME

    def workdir(self, account_id: AccountId) -> Path:
        """The directory passed to ``rclone bisync`` as ``--workdir``."""
        return self._state_root / self._checked(account_id) / "bisync"

    def write(self, account_id: AccountId, settings: DriveSettings) -> Path:
        """Write the remote's settings, keeping everything rclone added.

        The token written by rclone after sign-in, and any other option the
        user or rclone set, are preserved; only the keys this application
        owns are replaced. The file is private (0600) because it holds the
        token, and is replaced atomically.
        """
        path = self.config_file(account_id)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.chmod(0o700)

        parser = self._read(path)
        if not parser.has_section(REMOTE_NAME):
            parser.add_section(REMOTE_NAME)
        for key in ("client_id", "client_secret"):
            parser.remove_option(REMOTE_NAME, key)
        for key, value in settings.as_options().items():
            parser.set(REMOTE_NAME, key, value)

        self._save(path, parser)
        return path

    def save_token(self, account_id: AccountId, token: str) -> None:
        """Store the token obtained by signing in, keeping all other options.

        Raises:
            ValueError: The account's remote has not been written yet, or the
                token is not on a single line.
        """
        if not token.strip() or _FORBIDDEN_IN_VALUES.search(token):
            raise ValueError("The token must be non-empty and on one line")
        path = self.config_file(account_id)
        parser = self._read(path)
        if not parser.has_section(REMOTE_NAME):
            raise ValueError("The account's rclone remote has not been configured")
        parser.set(REMOTE_NAME, TOKEN_KEY, token)
        self._save(path, parser)

    @staticmethod
    def _save(path: Path, parser: configparser.RawConfigParser) -> None:
        text = io.StringIO()
        parser.write(text)
        temporary = path.with_name(f".{CONFIG_FILE_NAME}.tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as file:
            file.write(text.getvalue())
        os.replace(temporary, path)

    def has_token(self, account_id: AccountId) -> bool:
        """Whether the account has signed in, i.e. rclone stored a token."""
        parser = self._read(self.config_file(account_id))
        return bool(parser.get(REMOTE_NAME, TOKEN_KEY, fallback="").strip())

    @staticmethod
    def _read(path: Path) -> configparser.RawConfigParser:
        parser = _new_parser()
        if path.exists():
            parser.read(path)
        return parser

    @staticmethod
    def _checked(account_id: AccountId) -> str:
        if not _SAFE_ACCOUNT_ID.fullmatch(account_id):
            raise ValueError("Account id may only contain letters, digits, '-' and '_'")
        return account_id
