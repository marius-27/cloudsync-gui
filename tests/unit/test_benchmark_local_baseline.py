"""Local baseline counts actual rclone copy records and protects output."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from benchmarks.local_baseline import copied_totals


def test_counts_only_numeric_new_copy_records(tmp_path: Path) -> None:
    log = tmp_path / "rclone.jsonl"
    records = [
        {"msg": "Copied (new)", "size": 11},
        {"msg": "Copied (new)", "size": 17},
        {"msg": "Copied (new)", "size": True},
        {"msg": "Skipped copy as --dry-run is set", "size": 99},
    ]
    log.write_text("\n".join(json.dumps(record) for record in records))
    assert copied_totals(log) == (2, 28)


@pytest.mark.skipif(shutil.which("rclone") is None, reason="rclone is not installed")
def test_existing_output_is_not_overwritten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "result.json"
    output.write_text("preserve")
    # rclone treats this as an option: the baseline must isolate it, including
    # when it queries the rclone version before starting the copy.
    monkeypatch.setenv("RCLONE_VERSION", "not-a-boolean")
    result = subprocess.run(
        [sys.executable, "-m", "benchmarks.local_baseline", "--output", str(output)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert "FileExistsError" in result.stderr
    assert output.read_text() == "preserve"
