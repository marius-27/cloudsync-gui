"""The application's own rclone configuration, one file per Google account.

rclone keeps each remote's OAuth token in its configuration file and
rewrites the file whenever it refreshes the token. Giving every account its
own file means two accounts syncing at the same time can never overwrite
each other's token. The user's own ``~/.config/rclone/rclone.conf`` is never
read or written: every command passes ``--config`` with these files.
"""

import configparser
import io
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path

from cloudsync_gui.domain.contracts import (
    CredentialStore,
    CredentialStoreError,
    CredentialStoreUnavailableError,
)
from cloudsync_gui.domain.errors import DomainError
from cloudsync_gui.domain.models import (
    AccountId,
    CredentialKey,
    CredentialKind,
    OAuthClient,
    Secret,
)
from cloudsync_gui.infrastructure.locations import remove_account_directory
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_file,
)
from cloudsync_gui.infrastructure.providers.google_drive.encryption import (
    ConfigDecryptionError,
    decrypt_config,
    encrypt_config,
)
from cloudsync_gui.infrastructure.providers.google_drive.encryption import (
    is_encrypted as is_encrypted_text,
)

REMOTE_NAME = "gdrive"
"""The remote's name inside each account's file, e.g. ``gdrive:/Documents``."""

CONFIG_FILE_NAME = "rclone.conf"
FILTERS_FILE_NAME = "filters.txt"
TOKEN_KEY = "token"
CLIENT_KEYS = ("client_id", "client_secret")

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
    client_secret: str | None = field(default=None, repr=False)
    """Kept out of ``repr``: settings may end up in an error or a log."""

    def __post_init__(self) -> None:
        for name in ("client_id", "client_secret"):
            value = getattr(self, name)
            if value is not None and (
                not value.strip() or _FORBIDDEN_IN_VALUES.search(value)
            ):
                raise ValueError(f"{name} must be non-empty and on one line")
        if (self.client_id is None) != (self.client_secret is None):
            raise ValueError("client_id and client_secret go together")

    @classmethod
    def with_client(
        cls, scope: DriveScope, client: OAuthClient | None
    ) -> DriveSettings:
        if client is None:
            return cls(scope=scope)
        return cls(
            scope=scope,
            client_id=client.client_id,
            client_secret=client.client_secret,
        )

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


def default_cache_root() -> Path:
    """``$XDG_CACHE_HOME/cloudsync-gui/rclone``, usually ``~/.cache/...``.

    Without it every account would share rclone's ``~/.cache/rclone``.
    """
    return (
        _xdg_dir("XDG_CACHE_HOME", Path.home() / ".cache") / "cloudsync-gui" / "rclone"
    )


@dataclass(frozen=True, slots=True)
class RcloneAccountFiles:
    """Where rclone keeps one account's data; passed to every command."""

    config_file: Path
    cache_dir: Path
    config_password: Secret | None = None
    """Decrypts the configuration; None when it is not encrypted."""


class RcloneConfigAccessError(OSError):
    """The configuration is encrypted and its password cannot be obtained.

    Raised when the keyring is missing, locked or refused. The file is then
    never overwritten, so nothing is lost once the keyring is back.
    """


PASSWORD_BYTES = 32
"""Entropy of a generated configuration password (256 bits)."""


def _new_parser() -> configparser.RawConfigParser:
    # Raw: no "%" interpolation, which would corrupt tokens containing "%".
    return configparser.RawConfigParser()


class RcloneConfigStore:
    """Creates and updates each account's rclone configuration file.

    With a credential store, every file is encrypted in rclone's own format
    (see :mod:`.encryption`) under a random password kept in that store,
    one password per account. Plain files left from before are encrypted
    the next time they are written. Without a usable keyring the file stays
    plain, readable only by the user (0600), as rclone itself would keep it.
    """

    def __init__(
        self,
        config_root: Path | None = None,
        state_root: Path | None = None,
        cache_root: Path | None = None,
        *,
        credentials: CredentialStore | None = None,
    ) -> None:
        self._credentials = credentials
        self._config_root = config_root or default_config_root()
        self._state_root = state_root or default_state_root()
        self._cache_root = cache_root or default_cache_root()
        for root in (self._config_root, self._state_root, self._cache_root):
            if not root.is_absolute():
                raise ValueError(f"Root directories must be absolute: {root}")

    def config_file(self, account_id: AccountId) -> Path:
        """The file passed to rclone as ``--config``."""
        return self._config_root / self._checked(account_id) / CONFIG_FILE_NAME

    def cache_dir(self, account_id: AccountId) -> Path:
        """The directory passed to rclone as ``--cache-dir``."""
        return self._cache_root / self._checked(account_id)

    def files(self, account_id: AccountId) -> RcloneAccountFiles:
        """Everything a command needs to stay within the account's own data.

        Raises:
            RcloneConfigAccessError: The file is encrypted and its password
                is not available.
        """
        path = self.config_file(account_id)
        password = None
        if self.is_encrypted(account_id):
            password = self._password(account_id, create=False)
            if password is None:
                raise RcloneConfigAccessError(
                    "The Google Drive sign-in cannot be decrypted; please sign in "
                    "again."
                )
        return RcloneAccountFiles(
            config_file=path,
            cache_dir=self.cache_dir(account_id),
            config_password=password,
        )

    def is_encrypted(self, account_id: AccountId) -> bool:
        """Whether the account's file exists and is encrypted."""
        path = self.config_file(account_id)
        return path.exists() and is_encrypted_text(path.read_text())

    def workdir(self, account_id: AccountId) -> Path:
        """The directory passed to ``rclone bisync`` as ``--workdir``."""
        return self._state_root / self._checked(account_id) / "bisync"

    def prepare_workdir(self, account_id: AccountId) -> Path:
        """Create the account's bisync directory, private (0700), and return it.

        It holds listings of every file name in the account, which are as
        private as the files themselves.

        Raises:
            OSError: It cannot be created safely.
        """
        path = self.workdir(account_id)
        make_private_directory(path, private_from=self._state_root)
        return path

    def filters_file(self, account_id: AccountId) -> Path:
        """The account's filter rules (D29), beside its bisync directory.

        bisync keeps the rules' checksum next to them (``filters.txt.md5``).
        """
        return self._state_root / self._checked(account_id) / FILTERS_FILE_NAME

    def write_filters(self, account_id: AccountId, filters: str | None) -> Path | None:
        """Write the account's filter rules (0600) and return their file, or
        remove it (and bisync's checksum) when there are none.

        Raises:
            OSError: It cannot be written or removed safely.
        """
        path = self.filters_file(account_id)
        if filters is None:
            path.unlink(missing_ok=True)
            path.with_name(path.name + ".md5").unlink(missing_ok=True)
            return None
        make_private_directory(path.parent, private_from=self._state_root)
        if not path.exists() or path.read_text() != filters:
            write_private_file(path, filters)
        return path

    def write(self, account_id: AccountId, settings: DriveSettings) -> Path:
        """Write the remote's settings, keeping everything rclone added.

        The token written by rclone after sign-in, and any other option the
        user or rclone set, are preserved; only the keys this application
        owns are replaced. The file is private (0600) because it holds the
        token, and is replaced atomically.

        A different scope removes the token as well: Google granted it for the
        old scope only.

        Settings without an OAuth client keep the client already stored:
        callers that only know the account (such as starting a sync) must
        not silently switch it back to rclone's shared client. A different
        client removes the token, which only works with the client that
        issued it, so the account has to sign in again.
        """
        path = self.config_file(account_id)
        make_private_directory(path.parent, private_from=self._config_root)

        parser = self._read(account_id)
        if not parser.has_section(REMOTE_NAME):
            parser.add_section(REMOTE_NAME)
        previous_id = parser.get(REMOTE_NAME, "client_id", fallback=None)
        if settings.client_id is not None and settings.client_id != previous_id:
            parser.remove_option(REMOTE_NAME, TOKEN_KEY)
        previous_scope = parser.get(REMOTE_NAME, "scope", fallback=None)
        if previous_scope is not None and previous_scope != settings.scope.value:
            # A read-only token cannot write and a full one grants more than
            # the account now needs: the account signs in again.
            parser.remove_option(REMOTE_NAME, TOKEN_KEY)
        for key, value in settings.as_options().items():
            parser.set(REMOTE_NAME, key, value)

        self._save(account_id, parser)
        return path

    def save_token(self, account_id: AccountId, token: str) -> None:
        """Store the token obtained by signing in, keeping all other options.

        Raises:
            ValueError: The account's remote has not been written yet, or the
                token is not on a single line.
        """
        if not token.strip() or _FORBIDDEN_IN_VALUES.search(token):
            raise ValueError("The token must be non-empty and on one line")
        parser = self._read(account_id)
        if not parser.has_section(REMOTE_NAME):
            raise ValueError("The account's rclone remote has not been configured")
        parser.set(REMOTE_NAME, TOKEN_KEY, token)
        self._save(account_id, parser)

    def _save(
        self, account_id: AccountId, parser: configparser.RawConfigParser
    ) -> None:
        text = io.StringIO()
        parser.write(text)
        content = text.getvalue()
        password = self._password(account_id, create=True)
        if password is not None:
            content = encrypt_config(content, password)
        write_private_file(self.config_file(account_id), content)

    def client(self, account_id: AccountId) -> OAuthClient | None:
        """The account's own OAuth client, or None if it uses rclone's."""
        parser = self._read(account_id)
        client_id, client_secret = (
            parser.get(REMOTE_NAME, key, fallback="") for key in CLIENT_KEYS
        )
        if not client_id and not client_secret:
            return None
        try:
            return OAuthClient(client_id=client_id, client_secret=client_secret)
        except DomainError:
            return None

    def refresh_token(self, account_id: AccountId) -> str | None:
        """The OAuth refresh token rclone stored, if it can be read."""
        parser = self._read(account_id)
        try:
            token = json.loads(parser.get(REMOTE_NAME, TOKEN_KEY, fallback=""))
        except json.JSONDecodeError:
            return None
        value = token.get("refresh_token") if isinstance(token, dict) else None
        return value if isinstance(value, str) and value else None

    def remove(self, account_id: AccountId) -> None:
        """Delete the account's rclone.conf, cache and bisync state.

        Each lives in its own ``<root>/<account id>`` directory. Local and
        online files are never touched.
        """
        checked = self._checked(account_id)
        for root in (self._config_root, self._cache_root, self._state_root):
            remove_account_directory(root, checked)

    def has_token(self, account_id: AccountId) -> bool:
        """Whether the account has signed in, i.e. rclone stored a token."""
        parser = self._read(account_id)
        return bool(parser.get(REMOTE_NAME, TOKEN_KEY, fallback="").strip())

    def _read(self, account_id: AccountId) -> configparser.RawConfigParser:
        parser = _new_parser()
        path = self.config_file(account_id)
        if not path.exists():
            return parser
        text = path.read_text()
        if is_encrypted_text(text):
            password = self._password(account_id, create=False)
            try:
                if password is None:
                    raise ConfigDecryptionError("no password is stored")
                text = decrypt_config(text, password)
            except ConfigDecryptionError:
                # The keyring answered but has no matching password (it was
                # reset, or the file came from elsewhere): this file can never
                # be read again. Starting afresh only asks for a new sign-in.
                return parser
        parser.read_string(text)
        return parser

    def _password(self, account_id: AccountId, *, create: bool) -> Secret | None:
        """The account's configuration password, created on first need.

        Returns None when there is no keyring at all (or, without
        ``create``, when none was stored yet).

        Raises:
            RcloneConfigAccessError: The keyring is locked or failed; nothing
                may be written then, or an encrypted file could be replaced
                by a plain one.
        """
        if self._credentials is None:
            return None
        key = CredentialKey(account_id, CredentialKind.RCLONE_CONFIG_PASSWORD)
        try:
            password = self._credentials.get(key)
            if password is None and create:
                password = Secret(secrets.token_urlsafe(PASSWORD_BYTES))
                self._credentials.set(key, password)
        except CredentialStoreUnavailableError:
            return None
        except CredentialStoreError as error:
            raise RcloneConfigAccessError(
                f"The Google Drive sign-in is protected by "
                f"{self._credentials.description}, which could not be used: {error}"
            ) from error
        return password

    @staticmethod
    def _checked(account_id: AccountId) -> str:
        if not _SAFE_ACCOUNT_ID.fullmatch(account_id):
            raise ValueError("Account id may only contain letters, digits, '-' and '_'")
        return account_id
