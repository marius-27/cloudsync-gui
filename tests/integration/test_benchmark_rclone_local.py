"""Exercise benchmark tooling with real rclone and local directories only.

This does not connect to Google Drive or measure cloud performance.
"""

import os
import shutil
from pathlib import Path

import pytest
from benchmarks.dataset import MANIFEST, Profile, generate
from benchmarks.resources import measure
from benchmarks.verify import verify

RCLONE = shutil.which("rclone")
pytestmark = pytest.mark.skipif(RCLONE is None, reason="rclone is not installed")


def test_local_round_trip_uses_real_rclone_and_preserves_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert RCLONE is not None
    # rclone treats RCLONE_VERSION as a command option, so prove it is cleared.
    monkeypatch.setenv("RCLONE_VERSION", "not-a-boolean")
    # Do not let a user's rclone configuration or options affect this test.
    for key in list(os.environ):
        if key.startswith("RCLONE_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    source = tmp_path / "source"
    generate(source, "local-test", Profile(count=13, size=8192))
    remote = tmp_path / "local-stand-in"
    downloaded = tmp_path / "downloaded"

    upload = measure(
        [RCLONE, "--config", os.devnull, "copy", str(source / "data"), str(remote)],
        interval=0.02,
    )
    assert upload["command_exit_code"] == 0
    assert upload["sample_count"] >= 1
    assert verify(source / MANIFEST, remote).ok

    download = measure(
        [RCLONE, "--config", os.devnull, "copy", str(remote), str(downloaded)],
        interval=0.02,
    )
    assert download["command_exit_code"] == 0
    assert download["sample_count"] >= 1
    assert verify(source / MANIFEST, downloaded).ok
