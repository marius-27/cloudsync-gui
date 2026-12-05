"""Measure rclone local copies of synthetic files, without cloud accounts.

This is a tooling baseline, not a CloudSync or cloud-provider comparison.
The output must be a new file. All copied data is temporary under /tmp.
"""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TypedDict

from benchmarks.dataset import MANIFEST, PROFILES, generate
from benchmarks.resources import Result, measure
from benchmarks.verify import verify


class Run(TypedDict):
    profile: str
    trial: int
    manifest_sha256: str
    metrics: Result
    logged_files: int
    logged_bytes: int


def copied_totals(log: Path) -> tuple[int, int]:
    entries = [json.loads(line) for line in log.read_text().splitlines()]
    copies = [
        entry
        for entry in entries
        if entry.get("msg") == "Copied (new)" and type(entry.get("size")) is int
    ]
    return len(copies), sum(entry["size"] for entry in copies)


def run(rclone: str, root: Path) -> list[Run]:
    runs = []
    for name in ("small-1000", "small-10000"):
        profile = PROFILES[name]
        dataset = root / name
        generate(dataset, name, profile)
        manifest = dataset / MANIFEST
        manifest_sha256 = hashlib.sha256(manifest.read_bytes()).hexdigest()
        for trial in range(1, 4):
            target = root / f"{name}-{trial}"
            log = root / f"{name}-{trial}.jsonl"
            command = [
                rclone,
                "--config",
                os.devnull,
                "--use-json-log",
                "--log-file",
                str(log),
                "--stats",
                "0",
                "--stats-log-level",
                "NOTICE",
                "-v",
                "copy",
                str(dataset / "data"),
                str(target),
            ]
            metrics = measure(command, 0.02)
            if metrics["command_exit_code"] != 0:
                raise RuntimeError(f"rclone failed: {name}, trial {trial}")
            if not verify(manifest, target).ok:
                raise RuntimeError(f"Verification failed: {name}, trial {trial}")
            files, size = copied_totals(log)
            if files != profile.count or size != profile.count * profile.size:
                raise RuntimeError(f"Incomplete rclone copy log: {name}, trial {trial}")
            runs.append(
                Run(
                    profile=name,
                    trial=trial,
                    manifest_sha256=manifest_sha256,
                    metrics=metrics,
                    logged_files=files,
                    logged_bytes=size,
                )
            )
    return runs


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, required=True, help="new JSON file")
    args = parser.parse_args()
    rclone = shutil.which("rclone")
    if rclone is None:
        parser.error("rclone is not installed")
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("RCLONE_")
    }
    version = subprocess.run(
        [rclone, "version"], check=True, capture_output=True, text=True, env=environment
    ).stdout.splitlines()[0]
    # Claim the output before starting work; do not overwrite existing results.
    with (
        args.output.open("x", encoding="utf-8") as output,
        tempfile.TemporaryDirectory(
            prefix="cloudsync-local-study-", dir="/tmp"
        ) as temp,
    ):
        root = Path(temp)
        # rclone accepts RCLONE_* as options; isolate configuration and cache.
        for key in list(os.environ):
            if key.startswith("RCLONE_"):
                del os.environ[key]
        os.environ["HOME"] = temp
        os.environ["XDG_CONFIG_HOME"] = str(root / "config")
        os.environ["XDG_CACHE_HOME"] = str(root / "cache")
        filesystem = subprocess.run(
            ["stat", "-f", "-c", "%T", temp],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        result = {
            "kind": "local-rclone-copy-not-cloud",
            "rclone_version": version,
            "kernel": platform.release(),
            "architecture": platform.machine(),
            "filesystem": filesystem,
            "sample_interval_seconds": 0.02,
            "trials_per_profile": 3,
            "runs": run(rclone, root),
        }
        json.dump(result, output, indent=2)
        output.write("\n")
    print(f"Results written to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
