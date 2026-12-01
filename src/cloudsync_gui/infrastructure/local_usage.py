"""How much an account's local folder takes, and what its disk has left."""

import os
import shutil
import stat
from pathlib import Path

from cloudsync_gui.domain.models import LocalUsage


def measure_local(folder: Path) -> LocalUsage:
    """Add up the folder's files, without following links (FR-05).

    Slow for big folders: call it off the event loop. Folders that cannot
    be read are left out rather than failing the whole measure.

    Raises:
        OSError: ``folder`` itself cannot be read.
    """
    disk = shutil.disk_usage(folder)
    used = files = 0
    pending = [str(folder)]
    first = True
    while pending:
        directory = pending.pop()
        try:
            entries = list(os.scandir(directory))
        except OSError:
            if first:
                raise
            continue
        first = False
        for entry in entries:
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISDIR(info.st_mode):
                pending.append(entry.path)
            elif stat.S_ISREG(info.st_mode):
                used += info.st_size
                files += 1
    return LocalUsage(used=used, files=files, free=disk.free, total=disk.total)
