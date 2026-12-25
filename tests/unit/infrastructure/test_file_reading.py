"""Reading a file to show its content or compare it (D38)."""

import hashlib
import os
from pathlib import Path

import pytest
from PySide6.QtGui import QColor, QImage

from cloudsync_gui.domain.models import ContentKind
from cloudsync_gui.infrastructure.file_reading import read_content


def write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path


def test_utf8_text(tmp_path: Path) -> None:
    data = "Plan\nCină la 8 ✓\n".encode()
    found = read_content(write(tmp_path / "plan.txt", data))
    assert found.kind is ContentKind.TEXT
    assert found.text == "Plan\nCină la 8 ✓\n"
    assert found.size == len(data)
    assert found.sha256 == hashlib.sha256(data).hexdigest()
    assert found.path == tmp_path / "plan.txt"


def test_a_byte_order_mark_is_not_part_of_the_text(tmp_path: Path) -> None:
    found = read_content(write(tmp_path / "a.txt", b"\xef\xbb\xbfhi"))
    assert found.text == "hi"


def test_an_empty_file_is_empty_text(tmp_path: Path) -> None:
    found = read_content(write(tmp_path / "empty", b""))
    assert found.kind is ContentKind.TEXT
    assert found.text == ""
    assert found.sha256 == hashlib.sha256(b"").hexdigest()


@pytest.mark.parametrize(
    "data",
    [b"PK\x03\x04\x14\x00\x00\x00", "Windows: ăî".encode("cp1250"), b"text\0more"],
)
def test_other_content(tmp_path: Path, data: bytes) -> None:
    found = read_content(write(tmp_path / "file", data))
    assert found.kind is ContentKind.OTHER
    assert found.text is None


@pytest.mark.parametrize("extension", ["png", "jpg", "bmp"])
def test_pictures(tmp_path: Path, extension: str) -> None:
    image = QImage(4, 4, QImage.Format.Format_RGB32)
    image.fill(QColor("red"))
    path = tmp_path / f"photo.{extension}"
    assert image.save(str(path))
    found = read_content(path)
    assert found.kind is ContentKind.IMAGE
    assert found.text is None


def test_pictures_written_as_text_are_text(tmp_path: Path) -> None:
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>'
    assert read_content(write(tmp_path / "a.svg", svg)).kind is ContentKind.TEXT
    xpm = b'/* XPM */\nstatic char *a[] = {"1 1 1 1", "  c None", " "};\n'
    assert read_content(write(tmp_path / "a.xpm", xpm)).kind is ContentKind.TEXT


def test_over_the_limit_is_too_large_but_fully_digested(tmp_path: Path) -> None:
    data = b"line\n" * 300_000
    found = read_content(write(tmp_path / "big.log", data), text_limit=1000)
    assert found.kind is ContentKind.TOO_LARGE
    assert found.text is None
    assert found.size == len(data)
    assert found.sha256 == hashlib.sha256(data).hexdigest()


def test_exactly_at_the_limit_is_still_text(tmp_path: Path) -> None:
    found = read_content(write(tmp_path / "a.txt", b"x" * 1000), text_limit=1000)
    assert found.kind is ContentKind.TEXT
    assert found.text == "x" * 1000


def test_a_link_is_not_followed(tmp_path: Path) -> None:
    target = write(tmp_path / "real.txt", b"secret")
    (tmp_path / "link.txt").symlink_to(target)
    with pytest.raises(OSError):
        read_content(tmp_path / "link.txt")


def test_only_regular_files(tmp_path: Path) -> None:
    with pytest.raises(OSError):
        read_content(tmp_path / "missing.txt")
    with pytest.raises(OSError):
        read_content(tmp_path)


def test_a_pipe_is_refused_without_blocking(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe")
    with pytest.raises(OSError, match="not a regular file"):
        read_content(tmp_path / "pipe")
