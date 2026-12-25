"""What a file holds, as far as the application can show it (D38)."""

from pathlib import Path

import pytest

from cloudsync_gui.domain.models import ContentKind, FileContent


def content(
    kind: ContentKind, *, text: str | None = None, digest: str = "ab"
) -> FileContent:
    return FileContent(path=Path("/f"), kind=kind, size=2, sha256=digest, text=text)


def test_text_is_given_exactly_for_text_content() -> None:
    assert content(ContentKind.TEXT, text="hi").text == "hi"
    assert content(ContentKind.IMAGE).text is None
    with pytest.raises(ValueError, match="exactly for text"):
        content(ContentKind.TEXT)
    with pytest.raises(ValueError, match="exactly for text"):
        content(ContentKind.OTHER, text="hi")


def test_same_bytes_by_size_and_digest() -> None:
    first = content(ContentKind.OTHER)
    assert first.same_as(content(ContentKind.OTHER, digest="ab"))
    assert not first.same_as(content(ContentKind.OTHER, digest="cd"))
    larger = FileContent(path=Path("/g"), kind=ContentKind.OTHER, size=3, sha256="ab")
    assert not first.same_as(larger)
