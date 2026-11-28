"""Which local folders may be synchronized at all (FR-03, FR-07).

Synchronizing a folder copies everything in it to the cloud and lets the
cloud change or delete everything in it. Some places must therefore never
be chosen: those holding settings and sign-in data, the home folder as a
whole, the system's own folders and folders emptied at every restart.

Only paths are compared here; resolving symbolic links and looking at the
disk is the infrastructure's part.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from cloudsync_gui.domain.models.sync_target import SyncDirection, paths_overlap


class FolderIssue(StrEnum):
    """Why a folder cannot be synchronized."""

    NOT_ABSOLUTE = "not_absolute"
    PRIVATE_DATA = "private_data"
    """Is, holds or lies in settings and sign-in data (e.g. ``~/.config``)."""
    HOME_FOLDER = "home_folder"
    SYSTEM_FOLDER = "system_folder"
    TEMPORARY_FOLDER = "temporary_folder"
    """Emptied when the computer restarts: a two-way run would then see
    every file as deleted."""
    SHARED_WITH_ACCOUNT = "shared_with_account"
    """Is, holds or lies in another account's folder."""
    DRIVE_NOT_MOUNTED = "drive_not_mounted"
    """The drive the folder was on is not mounted (the folder, or an empty
    mount point in its place, may still be there)."""
    IS_A_FILE = "is_a_file"
    MISSING = "missing"
    NOT_READABLE = "not_readable"
    NOT_WRITABLE = "not_writable"


@dataclass(frozen=True, slots=True)
class FolderProblem:
    issue: FolderIssue
    other_account: str | None = None
    """For :attr:`FolderIssue.SHARED_WITH_ACCOUNT`: that account's name."""
    mount_point: Path | None = None
    """For :attr:`FolderIssue.DRIVE_NOT_MOUNTED`: where it should be."""


type FolderChecker = Callable[
    [Path, SyncDirection, Iterable[tuple[str, Path]]], FolderProblem | None
]
"""Checks a folder chosen for a new account, given the other accounts'
names and folders; the folder may not exist yet."""


SYSTEM_FOLDERS = tuple(
    Path(p)
    for p in (
        "/bin",
        "/boot",
        "/dev",
        "/etc",
        "/lib",
        "/lib32",
        "/lib64",
        "/opt",
        "/proc",
        "/root",
        "/run",
        "/sbin",
        "/sys",
        "/usr",
        "/var",
    )
)
"""The system's own folders, and anything inside them."""

TEMPORARY_FOLDERS = (Path("/tmp"), Path("/var/tmp"))

REMOVABLE_MEDIA_FOLDERS = (Path("/run/media"), Path("/media"), Path("/mnt"))
"""Where drives are mounted: allowed, even inside a system folder."""


def _inside_any(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path == root or path.is_relative_to(root) for root in roots)


@dataclass(frozen=True, slots=True, kw_only=True)
class FolderRules:
    """The places a synchronized folder must keep away from.

    All paths are expected with symbolic links already resolved. Empty
    rules allow every folder (useful in tests working in ``/tmp``).
    """

    protected: tuple[Path, ...] = ()
    """Settings and sign-in data: neither the folder, inside, nor around."""
    home: Path | None = None
    """The user's home folder; folders inside it are always allowed (on
    some systems it lies in ``/var/home``)."""
    system: tuple[Path, ...] = ()
    temporary: tuple[Path, ...] = ()
    removable_media: tuple[Path, ...] = ()

    @classmethod
    def standard(cls, *, home: Path, protected: tuple[Path, ...]) -> FolderRules:
        """The rules for this computer's usual Linux layout."""
        return cls(
            protected=protected,
            home=home,
            system=SYSTEM_FOLDERS,
            temporary=TEMPORARY_FOLDERS,
            removable_media=REMOVABLE_MEDIA_FOLDERS,
        )

    def location_issue(self, folder: Path) -> FolderIssue | None:
        """What is wrong with where ``folder`` is, if anything."""
        if not folder.is_absolute():
            return FolderIssue.NOT_ABSOLUTE
        if any(paths_overlap(folder, root) for root in self.protected):
            return FolderIssue.PRIVATE_DATA
        if self.home is not None:
            if folder == self.home:
                return FolderIssue.HOME_FOLDER
            if folder.is_relative_to(self.home):
                return None
        if _inside_any(folder, self.temporary):
            return FolderIssue.TEMPORARY_FOLDER
        if _inside_any(folder, self.removable_media):
            return None
        if (self.system or self.home is not None) and folder == Path(folder.anchor):
            return FolderIssue.SYSTEM_FOLDER  # the whole disk
        if _inside_any(folder, self.system):
            return FolderIssue.SYSTEM_FOLDER
        return None
