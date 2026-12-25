"""What a file holds, as far as the application can show it (D38)."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path


class ContentKind(StrEnum):
    """How a file's content can be shown."""

    TEXT = "text"
    """UTF-8 text small enough to show and compare line by line."""
    IMAGE = "image"
    """A picture the application can draw."""
    TOO_LARGE = "too_large"
    """Too large to show as text; only compared as a whole."""
    OTHER = "other"
    """Neither text nor a picture (PDF, office documents, archives...)."""


@dataclass(frozen=True, slots=True)
class FileContent:
    """A file read for showing: its kind, and its text when it is text."""

    path: Path
    kind: ContentKind
    size: int
    sha256: str
    """The whole file's SHA-256, hex; equal digests mean equal files."""
    text: str | None = None
    """The decoded text, only for :attr:`ContentKind.TEXT`."""

    def __post_init__(self) -> None:
        if (self.text is not None) != (self.kind is ContentKind.TEXT):
            raise ValueError("Text is given exactly for text content")

    def same_as(self, other: FileContent) -> bool:
        """Whether both files hold exactly the same bytes."""
        return self.size == other.size and self.sha256 == other.sha256
