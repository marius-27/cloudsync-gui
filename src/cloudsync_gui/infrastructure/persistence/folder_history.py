"""Whether each account's folder held files at its last successful run."""

import json
import logging
import os
from pathlib import Path

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.infrastructure.permissions import (
    make_private_directory,
    write_private_file,
)

_log = logging.getLogger(__name__)

FILE_NAME = "folders-with-files.json"


def default_history_file() -> Path:
    """``$XDG_STATE_HOME/cloudsync-gui/folders-with-files.json``."""
    xdg = os.environ.get("XDG_STATE_HOME", "")
    base = (
        Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"
    )
    return base / "cloudsync-gui" / FILE_NAME


class JsonFolderHistory:
    """A :class:`~cloudsync_gui.application.safety.FolderHistory` in a file.

    Only the ids of accounts whose folder had files are kept. An unreadable
    file counts as empty: that disables the warning, never a run.
    """

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or default_history_file()

    def had_files(self, account_id: AccountId) -> bool:
        return account_id in self._read()

    def remember(self, account_id: AccountId, *, has_files: bool) -> None:
        ids = self._read()
        if (account_id in ids) == has_files:
            return
        if has_files:
            ids.add(account_id)
        else:
            ids.discard(account_id)
        try:
            make_private_directory(self._path.parent, private_from=self._path.parent)
            write_private_file(self._path, json.dumps(sorted(ids), indent=1) + "\n")
        except (OSError, ValueError) as error:
            _log.warning("Could not save %s: %s", self._path, error)

    def _read(self) -> set[str]:
        try:
            data = json.loads(self._path.read_text())
        except FileNotFoundError:
            return set()
        except (OSError, ValueError) as error:
            _log.warning("Could not read %s: %s", self._path, error)
            return set()
        if not isinstance(data, list):
            return set()
        return {item for item in data if isinstance(item, str)}
