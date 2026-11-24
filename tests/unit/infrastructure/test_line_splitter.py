"""Turning output chunks into lines."""

from cloudsync_gui.infrastructure.processes import LineSplitter


def test_waits_for_newline() -> None:
    splitter = LineSplitter()
    assert splitter.feed(b"partial") == []
    assert splitter.feed(b" line\nnext") == ["partial line"]


def test_returns_several_lines_from_one_chunk() -> None:
    assert LineSplitter().feed(b"a\nb\nc\n") == ["a", "b", "c"]


def test_keeps_empty_lines() -> None:
    assert LineSplitter().feed(b"a\n\nb\n") == ["a", "", "b"]


def test_utf8_character_split_across_chunks() -> None:
    encoded = "ă".encode()
    splitter = LineSplitter()
    assert splitter.feed(b"Raport " + encoded[:1]) == []
    assert splitter.feed(encoded[1:] + b".docx\n") == ["Raport ă.docx"]


def test_removes_carriage_return() -> None:
    assert LineSplitter().feed(b"windows\r\n") == ["windows"]


def test_replaces_invalid_utf8() -> None:
    assert LineSplitter().feed(b"bad \xff byte\n") == ["bad � byte"]


def test_flush_returns_unterminated_line_once() -> None:
    splitter = LineSplitter()
    splitter.feed(b"no newline")
    assert splitter.flush() == ["no newline"]
    assert splitter.flush() == []
