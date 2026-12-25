"""A file the application kept aside instead of overwriting it (D37)."""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models.account import AccountId


@dataclass(frozen=True, slots=True)
class KeptBackup:
    """One file kept aside: where it is, and where it was in the local folder."""

    account_id: AccountId
    run_folder: Path
    """The folder of the run or decision that kept it."""
    path: PurePosixPath
    """Its place in the account's local folder, relative to the folder's root."""
    taken_at: datetime | None
    """When the run started (local time, aware), or None for a folder not
    named by the application."""
    size: int
    modified_at: datetime
    """When the file itself was last changed, before it was kept (aware)."""
    beside_original: bool = False
    """Kept by the sync client in the synchronized folder itself, next to
    the file (OneDrive's ``safeBackup``), rather than by the application in
    its backups folder; ``run_folder`` is then the account's local folder."""

    @property
    def file(self) -> Path:
        """The kept file on disk."""
        return self.run_folder.joinpath(*self.path.parts)
