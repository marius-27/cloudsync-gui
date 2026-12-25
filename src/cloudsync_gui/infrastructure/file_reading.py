"""Reading a file to show its content or compare it with another (D38).

The file is read once: its whole SHA-256 is computed on the way, and only
its beginning is kept, up to the text limit. A picture is recognized by
Qt from its first bytes; other content is text when it is UTF-8 without
NUL bytes and within the limit. A link is never followed. Reading a large
file takes time, so call this off the Qt thread.
"""

import hashlib
import os
import stat
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImageReader

from cloudsync_gui.domain.models import ContentKind, FileContent

TEXT_LIMIT = 5 * 1024 * 1024
"""The largest file shown as text, in bytes (5 MiB)."""

_CHUNK = 1024 * 1024


def read_content(path: Path, *, text_limit: int = TEXT_LIMIT) -> FileContent:
    """``path``'s kind, size, digest and, for text, its text.

    Raises:
        OSError: The file is missing, a link, not a regular file, or cannot
            be read.
    """
    # Without O_NONBLOCK, opening a named pipe would wait for a writer.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as file:
        status = os.fstat(file.fileno())
        if not stat.S_ISREG(status.st_mode):
            raise OSError(f"{path} is not a regular file")
        digest = hashlib.sha256()
        head = bytearray()
        size = 0
        while chunk := file.read(_CHUNK):
            digest.update(chunk)
            size += len(chunk)
            if len(head) <= text_limit:
                head += chunk[: text_limit + 1 - len(head)]
    kind, text = _kind(bytes(head), size, text_limit)
    return FileContent(
        path=path, kind=kind, size=size, sha256=digest.hexdigest(), text=text
    )


def _kind(head: bytes, size: int, text_limit: int) -> tuple[ContentKind, str | None]:
    if head and _is_image(head):
        return ContentKind.IMAGE, None
    if size > text_limit:
        return ContentKind.TOO_LARGE, None
    if b"\0" in head:
        return ContentKind.OTHER, None
    try:
        return ContentKind.TEXT, head.decode("utf-8-sig")
    except UnicodeDecodeError:
        return ContentKind.OTHER, None


def _is_image(head: bytes) -> bool:
    buffer = QBuffer()
    buffer.setData(QByteArray(head[:4096]))
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    try:
        found = QImageReader.imageFormat(buffer)
    finally:
        buffer.close()
    # Qt also reads some text formats as pictures (XPM, XBM, PBM in ASCII);
    # those are shown as the text they are.
    return bool(found.data()) and bytes(found.data()) not in _TEXT_PICTURES


_TEXT_PICTURES = {b"xpm", b"xbm", b"pbm", b"pgm", b"ppm", b"svg"}
