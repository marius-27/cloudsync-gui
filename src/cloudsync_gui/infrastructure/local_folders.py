"""The folders inside an account's local folder, to choose which ones to
synchronize (FR-03, D26).

Only real folders are listed. Symbolic links are neither listed nor
followed: one could lead out of the synchronized folder, and the engines
treat them differently (rclone skips them by default).
"""

import os
import stat
from pathlib import Path, PurePosixPath

from cloudsync_gui.domain.models import FolderListing, FolderListingFailure


def list_local_folders(
    root: Path, folder: PurePosixPath | None
) -> FolderListing | FolderListingFailure:
    """The folders directly inside ``root/folder`` (None: ``root`` itself)."""
    if not root.is_dir():
        return FolderListingFailure(
            f"The folder {root} is not available on this computer."
        )
    target = root
    for part in () if folder is None else folder.parts:
        target = target / part
        try:
            mode = os.lstat(target).st_mode
        except OSError:
            mode = 0
        if not stat.S_ISDIR(mode):
            # Missing, a file, or a link: never followed out of the folder.
            return FolderListingFailure(f"The folder {folder} is not on this computer.")
    try:
        with os.scandir(target) as entries:
            names = tuple(
                entry.name for entry in entries if entry.is_dir(follow_symlinks=False)
            )
    except OSError as error:
        return FolderListingFailure(
            f"The folders in {target} could not be read: {error.strerror or error}"
        )
    return FolderListing(folder, names)
