"""Verify copies against the benchmark manifest without changing data."""

import json
import shutil
from pathlib import Path

import pytest
from benchmarks.dataset import MANIFEST, Profile, generate
from benchmarks.verify import verify


def test_exact_copy_and_damaged_copy(tmp_path: Path) -> None:
    original = tmp_path / "original"
    generate(original, "test", Profile(count=4, size=32))
    downloaded = tmp_path / "downloaded"
    shutil.copytree(original / "data", downloaded)
    manifest = original / MANIFEST
    assert verify(manifest, downloaded).ok

    records = json.loads(manifest.read_text())["files"]
    first = downloaded / Path(records[0]["path"]).relative_to("data")
    second = downloaded / Path(records[1]["path"]).relative_to("data")
    third = downloaded / Path(records[2]["path"]).relative_to("data")
    first.write_bytes(b"x" * 32)
    second.unlink()
    third.unlink()
    third.symlink_to(first)
    (downloaded / "extra.txt").write_text("extra")
    result = verify(manifest, downloaded)
    assert result.changed == [first.relative_to(downloaded).as_posix()]
    assert second.relative_to(downloaded).as_posix() in result.missing
    assert third.relative_to(downloaded).as_posix() in result.missing
    assert result.unsafe == [third.relative_to(downloaded).as_posix()]
    assert result.extra == ["extra.txt"]
    assert not result.ok


@pytest.mark.parametrize(
    "name", ["../outside", "data/../outside", "/etc/passwd", "data/a\\b"]
)
def test_rejects_unsafe_manifest_paths(tmp_path: Path, name: str) -> None:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {"format": 1, "files": [{"path": name, "size": 1, "sha256": "0" * 64}]}
        )
    )
    data = tmp_path / "data"
    data.mkdir()
    with pytest.raises(ValueError):
        verify(manifest, data)


def test_rejects_symbolic_link_as_payload(tmp_path: Path) -> None:
    original = tmp_path / "original"
    generate(original, "test", Profile(count=1, size=5))
    link = tmp_path / "link"
    link.symlink_to(original / "data", target_is_directory=True)
    with pytest.raises(ValueError):
        verify(original / MANIFEST, link)
