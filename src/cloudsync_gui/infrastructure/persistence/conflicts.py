"""Each account's conflicts in ``$XDG_STATE_HOME/cloudsync-gui/conflicts`` (D32).

One private JSON file per account, replaced atomically. A file that cannot
be read is set aside under a new name, never overwritten, and the account
starts with no conflicts: the versions themselves are still on disk.
"""

import json
import logging
import os
from datetime import datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.contracts import ConflictStore
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    ConflictChoice,
    SyncConflict,
    is_safe_account_id,
)
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_file,
)
from cloudsync_gui.infrastructure.persistence.config_backups import (
    default_state_root,
)

_log = logging.getLogger(__name__)

CONFLICTS_DIRECTORY = "conflicts"
FORMAT_VERSION = 1


def _path(value: PurePosixPath | None) -> str | None:
    return None if value is None else str(value)


def _to_json(conflict: SyncConflict) -> dict[str, object]:
    return {
        "path": str(conflict.path),
        "detected_at": conflict.detected_at.isoformat(),
        "local_copy": _path(conflict.local_copy),
        "online_copy": _path(conflict.online_copy),
        "choice": None if conflict.choice is None else conflict.choice.value,
        "resolved_at": (
            None if conflict.resolved_at is None else conflict.resolved_at.isoformat()
        ),
    }


def _optional_path(value: object) -> PurePosixPath | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Not a path: {value!r}")
    return PurePosixPath(value)


def _optional_time(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"Not a time: {value!r}")
    return datetime.fromisoformat(value)


def _from_json(account_id: AccountId, data: object) -> SyncConflict:
    if not isinstance(data, dict):
        raise ValueError(f"Not a conflict: {data!r}")
    path, detected = data.get("path"), data.get("detected_at")
    if not isinstance(path, str) or not isinstance(detected, str):
        raise ValueError(f"Not a conflict: {data!r}")
    choice = data.get("choice")
    if choice is not None and not isinstance(choice, str):
        raise ValueError(f"Not a choice: {choice!r}")
    return SyncConflict(
        account_id=account_id,
        path=PurePosixPath(path),
        detected_at=datetime.fromisoformat(detected),
        local_copy=_optional_path(data.get("local_copy")),
        online_copy=_optional_path(data.get("online_copy")),
        choice=None if choice is None else ConflictChoice(choice),
        resolved_at=_optional_time(data.get("resolved_at")),
    )


def default_conflicts_root() -> Path:
    return default_state_root() / CONFLICTS_DIRECTORY


class JsonConflictStore(ConflictStore):
    def __init__(self, root: Path | None = None) -> None:
        self._root = root or default_conflicts_root()
        if not self._root.is_absolute():
            raise ValueError(f"The conflicts folder must be absolute: {self._root}")

    def file(self, account_id: AccountId) -> Path:
        if not is_safe_account_id(account_id):
            raise ValueError(f"Unsafe account id: {account_id!r}")
        return self._root / f"{account_id}.json"

    def load(self, account_id: AccountId) -> list[SyncConflict]:
        path = self.file(account_id)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        try:
            data = json.loads(text)
            if not isinstance(data, dict) or data.get("version") != FORMAT_VERSION:
                raise ValueError("unknown format")
            items = data.get("conflicts")
            if not isinstance(items, list):
                raise ValueError("no list of conflicts")
            return [_from_json(account_id, item) for item in items]
        except (ValueError, DomainValidationError) as error:
            aside = path.with_name(
                f"{path.name}.unreadable-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
            )
            os.replace(path, aside)
            _log.error(
                "Unreadable conflicts file %s set aside as %s: %s", path, aside, error
            )
            return []

    def save(self, account_id: AccountId, conflicts: list[SyncConflict]) -> None:
        path = self.file(account_id)
        make_private_directory(self._root, private_from=self._root.parent)
        document = {
            "version": FORMAT_VERSION,
            "conflicts": [_to_json(conflict) for conflict in conflicts],
        }
        write_private_file(path, json.dumps(document, indent=1) + "\n")
