"""Writes the OneDrive client's configuration for each account.

Every account gets its own configuration directory, passed to the client
with ``--confdir``. The client keeps its login (``refresh_token``) and its
sync database there, so accounts never share state. The user's own
``~/.config/onedrive`` is never read or written.
"""

import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models import AccountId, CloudAccount, SyncDirection
from cloudsync_gui.infrastructure.locations import remove_account_directory
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_file,
)
from cloudsync_gui.infrastructure.providers.onedrive.selection import (
    EVERYTHING,
    OneDriveRules,
    onedrive_rules,
)

CONFIG_FILE_NAME = "config"
DATABASE_FILE_NAME = "items.sqlite3"
"""The client's sync database inside a configuration directory."""

SYNC_LIST_FILE_NAME = "sync_list"
"""The client's "only these folders" rules (D28)."""

SELECTION_MARKER_NAME = "cloudsync-applied-selection"
"""The rules the client last ran with successfully, as their signature."""

TWO_WAY_MARKER_NAME = "cloudsync-two-way-ready"
"""Written once the first two-way synchronization, confirmed by the user,
has completed. It holds the local folder it was made for."""

MINIMUM_MONITOR_INTERVAL = 300
"""Seconds; the client enforces this minimum in monitor mode."""

MONITOR_LOG_FREQUENCY = 1
"""Monitor cycles between two progress reports (accepted by client v2.5.12)."""

DEFAULT_BIG_DELETE_THRESHOLD = 1000
"""The client's own default for classify_as_big_delete."""

_SAFE_ACCOUNT_ID = re.compile(r"[A-Za-z0-9_-]+")


def default_config_root() -> Path:
    """``$XDG_CONFIG_HOME/cloudsync-gui/onedrive``, usually ``~/.config/...``."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / "cloudsync-gui" / "onedrive"


@dataclass(frozen=True, slots=True, kw_only=True)
class OneDriveConfig:
    """The settings this application writes to an account's ``config`` file."""

    sync_dir: Path
    direction: SyncDirection = SyncDirection.BIDIRECTIONAL
    monitor_interval: int = MINIMUM_MONITOR_INTERVAL
    classify_as_big_delete: int = DEFAULT_BIG_DELETE_THRESHOLD
    rules: OneDriveRules = EVERYTHING
    """Which folders are synchronized (D28): skip_dir here, sync_list beside."""

    def __post_init__(self) -> None:
        if not self.sync_dir.is_absolute():
            raise ValueError(f"sync_dir must be absolute: {self.sync_dir}")
        if any(character in str(self.sync_dir) for character in '"\n\r\\'):
            raise ValueError(
                "sync_dir must not contain quotes, backslashes or newlines"
            )
        if self.monitor_interval < MINIMUM_MONITOR_INTERVAL:
            raise ValueError(
                f"monitor_interval must be at least {MINIMUM_MONITOR_INTERVAL} seconds"
            )
        if self.classify_as_big_delete < 1:
            raise ValueError("classify_as_big_delete must be at least 1")
        if any(
            character in path for path in self.rules.skip_dir for character in '"|\n\r'
        ):
            raise ValueError("skip_dir paths must not contain quotes, '|' or newlines")

    @classmethod
    def for_account(cls, account: CloudAccount) -> OneDriveConfig:
        """Build the configuration for ``account``'s sync target.

        Raises:
            ValueError: The account syncs a remote sub-folder (OneDrive
                folders are chosen with a selection instead), or its
                selection has names OneDrive does not allow.
        """
        target = account.sync_target
        if target.remote_path != PurePosixPath("/"):
            raise ValueError(
                "Syncing a OneDrive sub-folder is not supported yet; "
                "the remote path must be '/'"
            )
        return cls(
            sync_dir=target.local_path,
            direction=target.direction,
            monitor_interval=target.interval_seconds,
            classify_as_big_delete=account.deletion_limit,
            rules=onedrive_rules(target.selection),
        )

    def render(self) -> str:
        """The ``config`` file contents, in the client's ``key = "value"`` format."""
        settings: dict[str, str] = {
            "sync_dir": str(self.sync_dir),
            "monitor_interval": str(self.monitor_interval),
            # Report every monitor cycle: the client's default (12) prints the
            # start and end of only one cycle in twelve, which would leave the
            # account's status out of date for an hour.
            "monitor_log_frequency": str(MONITOR_LOG_FREQUENCY),
            "classify_as_big_delete": str(self.classify_as_big_delete),
            # The client's default, written out so it can never be lost: a
            # local file about to be replaced is kept as "-safeBackup-".
            "bypass_data_preservation": "false",
            # D24: a local file the client deletes (because it was deleted
            # online) goes to the desktop's trash, from where it can be
            # restored, instead of being deleted for good.
            "use_recycle_bin": "true",
        }
        if self.rules.skip_dir:
            settings["skip_dir"] = "|".join(self.rules.skip_dir)
        if self.direction is SyncDirection.DOWNLOAD_ONLY:
            # Never add cleanup_local_files: it deletes local data.
            settings["download_only"] = "true"
        elif self.direction is SyncDirection.UPLOAD_ONLY:
            settings["upload_only"] = "true"
            # Local deletions are not propagated: OneDrive stays a full copy.
            settings["no_remote_delete"] = "true"

        lines = [
            "# Written by CloudSync GUI. Changes made here will be overwritten.",
            *(f'{key} = "{value}"' for key, value in settings.items()),
        ]
        return "\n".join(lines) + "\n"


def parse_config(text: str) -> dict[str, str]:
    """Read ``key = "value"`` lines, ignoring comments and blank lines."""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        values[key] = value.removeprefix('"').removesuffix('"')
    return values


@dataclass(frozen=True, slots=True)
class ConfigWriteResult:
    """Where a configuration was written, and what the change implies."""

    config_dir: Path
    resync_required: bool
    """True when sync_dir changed for an account that has already synced.

    The client then needs ``--resync`` (documented behaviour), which must
    never be run without the user's explicit approval.
    """
    selection_changed: bool = False
    """True when the chosen folders changed since the client last ran
    successfully (it then needs a confirmed ``--resync``, D28)."""
    rules_signature: str = EVERYTHING.signature
    """To record once a run with these rules has succeeded."""


class OneDriveConfigStore:
    """Creates and updates per-account configuration directories."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = root if root is not None else default_config_root()
        if not self._root.is_absolute():
            raise ValueError(f"Configuration root must be absolute: {self._root}")

    def config_dir(self, account_id: AccountId) -> Path:
        """The directory passed to the client as ``--confdir``.

        Raises:
            ValueError: The id could escape the root, e.g. ``../x`` or ``a/b``.
        """
        if not _SAFE_ACCOUNT_ID.fullmatch(account_id):
            raise ValueError("Account id may only contain letters, digits, '-' and '_'")
        return self._root / account_id

    def write(self, account_id: AccountId, config: OneDriveConfig) -> ConfigWriteResult:
        """Write ``config`` for the account, creating its directory if needed.

        The directory is readable only by the user (0700) because the client
        stores the account's login token in it, and the file is replaced
        atomically so the client never reads a half-written configuration.
        """
        directory = self.config_dir(account_id)
        make_private_directory(directory, private_from=self._root)

        config_file = directory / CONFIG_FILE_NAME
        previous = parse_config(config_file.read_text()) if config_file.exists() else {}
        has_synced = (directory / DATABASE_FILE_NAME).exists()
        sync_dir_changed = previous.get("sync_dir") not in (None, str(config.sync_dir))
        was_two_way = (
            has_synced
            and bool(previous)
            # Written before the first run needed confirming: later files
            # have this setting, and their database may come from a dry run.
            and "bypass_data_preservation" not in previous
            and not sync_dir_changed
            and previous.get("download_only") != "true"
            and previous.get("upload_only") != "true"
        )
        if was_two_way and not self.is_two_way_ready(account_id, config.sync_dir):
            # Synchronized both ways before the first run needed confirming:
            # that merge has long been done.
            self.mark_two_way_ready(account_id, config.sync_dir)

        write_private_file(config_file, config.render())
        sync_list = directory / SYNC_LIST_FILE_NAME
        if config.rules.sync_list is None:
            sync_list.unlink(missing_ok=True)
        else:
            write_private_file(sync_list, config.rules.sync_list)

        signature = config.rules.signature
        applied = self.applied_selection(account_id)
        if applied is None and signature == EVERYTHING.signature:
            # Synchronized everything before selections existed.
            applied = signature
        return ConfigWriteResult(
            config_dir=directory,
            resync_required=has_synced and sync_dir_changed,
            selection_changed=has_synced and applied != signature,
            rules_signature=signature,
        )

    def applied_selection(self, account_id: AccountId) -> str | None:
        """The signature of the rules the client last ran with successfully."""
        try:
            return (self.config_dir(account_id) / SELECTION_MARKER_NAME).read_text()
        except OSError:
            return None

    def mark_selection_applied(self, account_id: AccountId, signature: str) -> None:
        write_private_file(
            self.config_dir(account_id) / SELECTION_MARKER_NAME, signature
        )

    def is_two_way_ready(self, account_id: AccountId, sync_dir: Path) -> bool:
        """Whether the first two-way synchronization of ``sync_dir`` was done.

        Until then, a two-way run would merge both sides (upload every local
        file, download every online one), which the user must confirm.
        """
        marker = self.config_dir(account_id) / TWO_WAY_MARKER_NAME
        try:
            return marker.read_text() == str(sync_dir)
        except OSError:
            return False

    def mark_two_way_ready(self, account_id: AccountId, sync_dir: Path) -> None:
        write_private_file(
            self.config_dir(account_id) / TWO_WAY_MARKER_NAME, str(sync_dir)
        )

    def forget_two_way(self, account_id: AccountId) -> bool:
        """Two-way runs must be confirmed again: after a one-way period, or
        once the client's record of earlier runs is lost. Whether the first
        two-way run had been done."""
        marker = self.config_dir(account_id) / TWO_WAY_MARKER_NAME
        try:
            marker.unlink()
        except FileNotFoundError:
            return False
        return True

    def remove(self, account_id: AccountId) -> None:
        """Delete the account's whole configuration directory.

        That is its login token, configuration and sync database. The
        account's sync folder is elsewhere and is never touched.
        """
        self.config_dir(account_id)  # validates the id
        remove_account_directory(self._root, account_id)
