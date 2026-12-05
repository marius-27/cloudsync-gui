"""Account profiles stored in a human-readable TOML file.

The file lists only what the application needs to remember: names, folders
and preferences. Login tokens never go here; they stay in each engine's own
private configuration directory.
"""

import os
import tomllib
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

import tomli_w

from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.errors import DomainError
from cloudsync_gui.domain.models import (
    DEFAULT_CONFLICT_POLICY,
    DEFAULT_GOOGLE_EXPORT_FORMAT,
    DEFAULT_SYNC_INTERVAL,
    AccountId,
    AccountProfile,
    CloudAccount,
    ConflictPolicy,
    GoogleExportFormat,
    ProviderType,
    SelectionMode,
    SelectiveSync,
    SyncDirection,
    SyncTarget,
)
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_file,
)

ACCOUNTS_FILE_VERSION = 1
"""Increased whenever the file layout changes, so old files can be migrated."""


class AccountStorageError(Exception):
    """The accounts file cannot be read or written safely."""


def default_accounts_file() -> Path:
    """``$XDG_CONFIG_HOME/cloudsync-gui/accounts.toml``."""
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".config"
    return base / "cloudsync-gui" / "accounts.toml"


def profile_to_record(profile: AccountProfile) -> dict[str, Any]:
    """One profile as a TOML table."""
    target = profile.account.sync_target
    record: dict[str, Any] = {
        "id": profile.id,
        "display_name": profile.display_name,
        "provider": profile.provider.value,
        "local_path": str(target.local_path),
        "remote_path": str(target.remote_path),
        "direction": target.direction.value,
        "sync_interval": target.interval_seconds,
        "created_at": profile.created_at,
        "start_automatically": profile.start_automatically,
    }
    if (
        profile.provider is ProviderType.GOOGLE_DRIVE
        and target.google_export_format is not DEFAULT_GOOGLE_EXPORT_FORMAT
    ):
        record["google_export_format"] = target.google_export_format.value
    if target.conflict_policy is not DEFAULT_CONFLICT_POLICY:
        record["conflict_policy"] = target.conflict_policy.value
    if target.deletion_limit is not None:
        record["deletion_limit"] = target.deletion_limit
    if target.mount_point is not None:
        record["mount_point"] = str(target.mount_point)
    if not target.selection.is_everything:
        selection = target.selection
        record["selection"] = {
            "mode": selection.mode.value,
            "included": [str(path) for path in selection.included],
            "excluded": [str(path) for path in selection.excluded],
        }
    if profile.remote_identity is not None:
        record["remote_identity"] = profile.remote_identity
    return record


def record_to_profile(record: dict[str, Any]) -> AccountProfile:
    """Rebuild a profile, letting the domain validate every value.

    Raises:
        AccountStorageError: A field is missing, has the wrong type, or is
            rejected by the domain rules.
    """
    try:
        created_at = record["created_at"]
        if not isinstance(created_at, datetime):
            raise TypeError("created_at must be a date and time")
        account = CloudAccount(
            id=AccountId(_text(record, "id")),
            display_name=_text(record, "display_name"),
            provider=ProviderType(_text(record, "provider")),
            sync_target=SyncTarget(
                local_path=Path(_text(record, "local_path")),
                remote_path=PurePosixPath(_text(record, "remote_path")),
                direction=SyncDirection(_text(record, "direction")),
                interval_seconds=_interval(record),
                deletion_limit=_optional_count(record, "deletion_limit"),
                mount_point=_optional_path(record, "mount_point"),
                selection=_selection(record),
                google_export_format=GoogleExportFormat(
                    _optional_export_format(record)
                ),
                conflict_policy=ConflictPolicy(_optional_conflict_policy(record)),
            ),
        )
        # Always written; a hand-edited file without it gets the safe default.
        start = record.get("start_automatically", False)
        if not isinstance(start, bool):
            raise TypeError("start_automatically must be true or false")
        identity = record.get("remote_identity")
        if identity is not None and not isinstance(identity, str):
            raise TypeError("remote_identity must be text")
        return AccountProfile(
            account=account,
            created_at=created_at,
            remote_identity=identity,
            start_automatically=start,
        )
    except (KeyError, TypeError, ValueError, DomainError) as error:
        name = record.get("display_name", record.get("id", "?"))
        raise AccountStorageError(f"Invalid account '{name}': {error}") from error


def _optional_export_format(record: dict[str, Any]) -> str:
    value = record.get("google_export_format", DEFAULT_GOOGLE_EXPORT_FORMAT.value)
    if not isinstance(value, str):
        raise TypeError("google_export_format must be text")
    return value


def _optional_conflict_policy(record: dict[str, Any]) -> str:
    value = record.get("conflict_policy", DEFAULT_CONFLICT_POLICY.value)
    if not isinstance(value, str):
        raise TypeError("conflict_policy must be text")
    return value


def _interval(record: dict[str, Any]) -> int:
    """Files written before the interval existed simply use the default."""
    value = record.get("sync_interval", DEFAULT_SYNC_INTERVAL)
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("sync_interval must be a whole number of seconds")
    return value


def _optional_count(record: dict[str, Any], key: str) -> int | None:
    """Files written before ``key`` existed have none (the default)."""
    value = record.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{key} must be a whole number")
    return value


def _selection(record: dict[str, Any]) -> SelectiveSync:
    """Files without a selection synchronize everything (the default)."""
    value = record.get("selection")
    if value is None:
        return SelectiveSync()
    if not isinstance(value, dict):
        raise TypeError("selection must be a table")
    folders: dict[str, tuple[str, ...]] = {}
    for key in ("included", "excluded"):
        paths = value.get(key, [])
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise TypeError(f"selection.{key} must be a list of folder paths")
        folders[key] = tuple(paths)
    mode = value.get("mode")
    if not isinstance(mode, str):
        raise TypeError("selection.mode must be text")
    return SelectiveSync(
        SelectionMode(mode),
        tuple(map(PurePosixPath, folders["included"])),
        tuple(map(PurePosixPath, folders["excluded"])),
    )


def _optional_path(record: dict[str, Any], key: str) -> Path | None:
    """Files written before ``key`` existed have none."""
    value = record.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"{key} must be text")
    return Path(value)


def _text(record: dict[str, Any], key: str) -> str:
    value = record[key]
    if not isinstance(value, str):
        raise TypeError(f"{key} must be text")
    return value


class TomlAccountRepository(AccountRepository):
    """Keeps all profiles in one TOML file, rewritten atomically on change."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_accounts_file()
        self._profiles: dict[AccountId, AccountProfile] | None = None

    @property
    def path(self) -> Path:
        return self._path

    def list_all(self) -> list[AccountProfile]:
        return list(self._load().values())

    def get(self, account_id: AccountId) -> AccountProfile | None:
        return self._load().get(account_id)

    def save(self, profile: AccountProfile) -> None:
        profiles = dict(self._load())
        profiles[profile.id] = profile
        self._write(profiles)

    def remove(self, account_id: AccountId) -> None:
        profiles = dict(self._load())
        if profiles.pop(account_id, None) is not None:
            self._write(profiles)

    def _load(self) -> dict[AccountId, AccountProfile]:
        if self._profiles is None:
            self._profiles = self._read()
        return self._profiles

    def _read(self) -> dict[AccountId, AccountProfile]:
        if not self._path.exists():
            return {}
        try:
            data = tomllib.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
            raise AccountStorageError(
                f"Cannot read {self._path}: {error}. The file was left unchanged."
            ) from error

        version = data.get("version")
        if version != ACCOUNTS_FILE_VERSION:
            raise AccountStorageError(
                f"{self._path} has format version {version!r}; this application "
                f"reads version {ACCOUNTS_FILE_VERSION}. It may come from a newer "
                "release. The file was left unchanged."
            )
        records = data.get("accounts", [])
        if not isinstance(records, list):
            raise AccountStorageError(f"{self._path}: 'accounts' must be a list")

        profiles: dict[AccountId, AccountProfile] = {}
        for record in records:
            if not isinstance(record, dict):
                raise AccountStorageError(
                    f"{self._path}: every account must be a table"
                )
            profile = record_to_profile(record)
            if profile.id in profiles:
                raise AccountStorageError(
                    f"{self._path}: duplicate account id {profile.id}"
                )
            profiles[profile.id] = profile
        return profiles

    def _write(self, profiles: dict[AccountId, AccountProfile]) -> None:
        document = {
            "version": ACCOUNTS_FILE_VERSION,
            "accounts": [profile_to_record(p) for p in profiles.values()],
        }
        text = tomli_w.dumps(document)
        try:
            make_private_directory(self._path.parent, private_from=self._path.parent)
            write_private_file(self._path, text)
        except OSError as error:
            raise AccountStorageError(f"Cannot save {self._path}: {error}") from error
        self._profiles = profiles
