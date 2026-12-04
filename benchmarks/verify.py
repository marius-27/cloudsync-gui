"""Verify a benchmark payload against a generator manifest.

Example: python -m benchmarks.verify /path/to/manifest.json /path/to/data
The command only reads files. It does not synchronize or modify a remote.
"""

import argparse
import hashlib
import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

from benchmarks.dataset import CHUNK_SIZE


@dataclass(frozen=True, slots=True)
class Expected:
    size: int
    sha256: str


@dataclass(frozen=True, slots=True)
class Verification:
    missing: list[str]
    extra: list[str]
    changed: list[str]
    unsafe: list[str]

    @property
    def ok(self) -> bool:
        return not (self.missing or self.extra or self.changed or self.unsafe)


def expected_files(manifest: Path) -> dict[str, Expected]:
    """Validate file records before using any of their paths."""
    data = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("format") != 1:
        raise ValueError("Unsupported manifest format")
    entries = data.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Manifest has no files")
    expected: dict[str, Expected] = {}
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("Invalid file record")
        name, size, digest = item.get("path"), item.get("size"), item.get("sha256")
        if not isinstance(name, str) or "\\" in name:
            raise ValueError("Invalid file path")
        path = PurePosixPath(name)
        if (
            path.is_absolute()
            or ".." in path.parts
            or len(path.parts) < 2
            or path.parts[0] != "data"
            or str(path) != name
        ):
            raise ValueError("File path must be a normalized path under data/")
        if type(size) is not int or size < 0:  # bool is not a byte size
            raise ValueError("Invalid file size")
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise ValueError("Invalid SHA-256")
        relative = str(path.relative_to("data"))
        if relative in expected:
            raise ValueError("Duplicate file path")
        expected[relative] = Expected(size, digest)
    return expected


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def verify(manifest: Path, payload: Path) -> Verification:
    expected = expected_files(manifest)
    if payload.is_symlink() or not payload.is_dir():
        raise ValueError("Payload must be an existing directory, not a symlink")
    actual: set[str] = set()
    unsafe: list[str] = []

    def onerror(error: OSError) -> None:
        raise error

    for current, dirs, files in os.walk(payload, followlinks=False, onerror=onerror):
        directory = Path(current)
        for name in [*dirs, *files]:
            path = directory / name
            relative = path.relative_to(payload).as_posix()
            if path.is_symlink():
                unsafe.append(relative)
            elif name in files:
                if path.is_file():
                    actual.add(relative)
                else:
                    unsafe.append(relative)
    missing = sorted(expected.keys() - actual)
    extra = sorted(actual - expected.keys())
    changed = []
    for name in sorted(actual & expected.keys()):
        file = payload / name
        entry = expected[name]
        if file.stat().st_size != entry.size or sha256(file) != entry.sha256:
            changed.append(name)
    return Verification(missing, extra, changed, sorted(unsafe))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("manifest", type=Path)
    parser.add_argument("payload", type=Path)
    args = parser.parse_args()
    try:
        result = verify(args.manifest, args.payload)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.exit(2, f"Verification failed: {error}\n")
    print(json.dumps({"ok": result.ok, **asdict(result)}, ensure_ascii=False, indent=2))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
