"""Create deterministic input datasets for synchronization benchmarks.

Usage: python -m benchmarks.dataset small-1000 /path/to/new/directory

The output directory must not exist. Content is synthetic and deterministic;
the manifest records each file's size and SHA-256. Do not select a directory
that is already synchronized to a real account without intending to upload it.
"""

import argparse
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

SEED = b"cloudsync-gui-benchmark-v1"
CHUNK_SIZE = 1024 * 1024
# 2024-01-01 UTC. Fixed file times keep timestamp-based comparisons stable.
FIXED_MTIME_NS = 1_704_067_200_000_000_000
MANIFEST = "manifest.json"


@dataclass(frozen=True, slots=True)
class Profile:
    count: int
    size: int


PROFILES = {
    "small-1000": Profile(1_000, 4 * 1024),
    "small-10000": Profile(10_000, 4 * 1024),
    "medium-100": Profile(100, 1024 * 1024),
    "large-1": Profile(1, 128 * 1024 * 1024),
}


def relative_name(index: int) -> str:
    """Use portable names with nested directories and some Unicode."""
    names = ("fișier", "café", "東京", "file")
    return f"data/group-{index % 10:02d}/nested/{names[index % 4]}-{index:05d}.bin"


def write_content(path: Path, name: str, size: int) -> str:
    """Stream deterministic, hard-to-compress bytes and return their hash."""
    digest = hashlib.sha256()
    name_bytes = name.encode("utf-8")
    with path.open("xb") as output:
        remaining = size
        chunk_index = 0
        while remaining:
            length = min(remaining, CHUNK_SIZE)
            generator = hashlib.shake_256()
            generator.update(SEED)
            generator.update(b"\0")
            generator.update(name_bytes)
            generator.update(chunk_index.to_bytes(8, "big"))
            chunk = generator.digest(length)
            output.write(chunk)
            digest.update(chunk)
            remaining -= length
            chunk_index += 1
    os.utime(path, ns=(FIXED_MTIME_NS, FIXED_MTIME_NS))
    return digest.hexdigest()


def generate(destination: Path, profile_name: str, profile: Profile) -> None:
    """Create one dataset without touching an existing destination."""
    if profile.count < 1 or profile.size < 1:
        raise ValueError("File count and size must be positive")
    destination.mkdir(parents=True, exist_ok=False)
    files = []
    for index in range(profile.count):
        name = relative_name(index)
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        sha256 = write_content(target, name, profile.size)
        files.append({"path": name, "size": profile.size, "sha256": sha256})
    manifest = {
        "format": 1,
        "profile": profile_name,
        "file_mtime_ns": FIXED_MTIME_NS,
        "files": files,
    }
    (destination / MANIFEST).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument("destination", type=Path, help="new output directory")
    args = parser.parse_args()
    generate(args.destination, args.profile, PROFILES[args.profile])
    print(f"Created {args.profile} in {args.destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
