"""Benchmark datasets are reproducible and never overwrite a target."""

import hashlib
import json
from pathlib import Path

import pytest
from benchmarks.dataset import FIXED_MTIME_NS, MANIFEST, Profile, generate


def test_two_datasets_have_identical_contents_and_valid_manifest(
    tmp_path: Path,
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    profile = Profile(count=13, size=513)
    generate(first, "test", profile)
    generate(second, "test", profile)
    assert (first / MANIFEST).read_bytes() == (second / MANIFEST).read_bytes()
    manifest = json.loads((first / MANIFEST).read_text(encoding="utf-8"))
    assert len(manifest["files"]) == profile.count
    assert any("fișier" in item["path"] for item in manifest["files"])
    assert any("東京" in item["path"] for item in manifest["files"])
    for item in manifest["files"]:
        left, right = first / item["path"], second / item["path"]
        assert left.read_bytes() == right.read_bytes()
        assert left.stat().st_size == item["size"] == profile.size
        assert left.stat().st_mtime_ns == FIXED_MTIME_NS
        assert hashlib.sha256(left.read_bytes()).hexdigest() == item["sha256"]


def test_existing_directory_and_contents_are_never_replaced(tmp_path: Path) -> None:
    destination = tmp_path / "existing"
    destination.mkdir()
    marker = destination / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        generate(destination, "test", Profile(count=1, size=5))
    assert marker.read_text(encoding="utf-8") == "keep"
    assert list(destination.iterdir()) == [marker]


def test_invalid_profile_does_not_create_directory(tmp_path: Path) -> None:
    destination = tmp_path / "new"
    with pytest.raises(ValueError):
        generate(destination, "bad", Profile(count=0, size=1))
    assert not destination.exists()
