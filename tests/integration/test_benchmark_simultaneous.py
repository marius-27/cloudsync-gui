"""Sample a local two-provider integration test, without cloud accounts.

The nested test uses real rclone on local folders and a simulated OneDrive
client. It exercises process-tree sampling; it is not a cloud benchmark.
"""

import os
import shutil
import sys
from pathlib import Path

import pytest
from benchmarks.resources import measure

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.skipif(
    shutil.which("rclone") is None, reason="rclone is not installed"
)


def test_sampler_tracks_tree_during_local_two_provider_scenario(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in list(os.environ):
        if key.startswith("RCLONE_"):
            monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    scenario = (
        ROOT / "tests/integration/test_cross_provider_synchronization.py"
    ).as_posix() + "::test_quitting_stops_both_engines_cleanly"
    result = measure([sys.executable, "-m", "pytest", "-q", scenario], interval=0.02)

    assert result["command_exit_code"] == 0
    assert result["sample_count"] >= 2
    # The scenario exercises both engines; sampling observes multiple processes.
    assert result["peak_process_count"] >= 3
    assert result["peak_summed_rss_bytes"] > 0
