"""Resource measurements preserve process identity and report sampled values."""

import json
import subprocess
import sys
from pathlib import Path

import pytest
from benchmarks.resources import Process, Sampler, descendants, parse_stat


def test_parse_linux_stat_with_spaces_and_parentheses() -> None:
    fields = ["S", "2", *(["0"] * 9), "12", "7", *(["0"] * 6), "99", "0", "10"]
    process = parse_stat(f"42 (name (with) spaces) {' '.join(fields)}", 4096)
    assert process == Process(42, 2, 99, 19, 40960)


def test_process_tree_does_not_include_unrelated_processes() -> None:
    processes = {
        1: Process(1, 0, 1, 10, 100),
        2: Process(2, 1, 2, 10, 200),
        3: Process(3, 2, 3, 10, 300),
        4: Process(4, 0, 4, 10, 400),
    }
    assert {item.pid for item in descendants(1, processes)} == {1, 2, 3}
    assert descendants(99, processes) == []


def test_cpu_counts_only_processes_observed_in_consecutive_samples() -> None:
    sampler = Sampler(ticks_per_second=100)
    sampler.add([Process(1, 0, 1, 100, 1000)])
    sampler.add([Process(1, 0, 1, 150, 2000), Process(2, 1, 2, 30, 500)])
    sampler.add([Process(1, 0, 5, 200, 3000), Process(2, 1, 2, 50, 400)])
    result = sampler.result(elapsed=2.0, exit_code=0, interval=0.5)
    assert result["sampled_cpu_seconds"] == 0.7
    assert result["average_cpu_percent_one_core"] == 35.0
    assert result["peak_summed_rss_bytes"] == 3400
    assert result["peak_process_count"] == 2


def test_cli_measures_child_and_writes_exit_status(tmp_path: Path) -> None:
    output = tmp_path / "measurement.json"
    code = (
        "import subprocess,sys,time; "
        "p=subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.7)']); "
        "time.sleep(0.6); p.wait(); sys.exit(7)"
    )
    command = [
        sys.executable,
        "-m",
        "benchmarks.resources",
        "--output",
        str(output),
        "--interval",
        "0.05",
        "--",
        sys.executable,
        "-c",
        code,
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert result.returncode == 7, result.stderr
    data = json.loads(output.read_text())
    assert data["command_exit_code"] == 7
    assert data["sample_count"] >= 2
    assert data["peak_process_count"] >= 2
    assert data["peak_summed_rss_bytes"] > 0
    assert data["wall_seconds"] >= 0.6
    previous = output.read_bytes()
    second = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert second.returncode != 0
    assert output.read_bytes() == previous


@pytest.mark.parametrize("interval", ["0", "-1", "nan", "inf"])
def test_cli_rejects_invalid_interval_without_creating_output(
    tmp_path: Path, interval: str
) -> None:
    output = tmp_path / "measurement.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "benchmarks.resources",
            "--output",
            str(output),
            "--interval",
            interval,
            "--",
            sys.executable,
            "-c",
            "pass",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    assert not output.exists()
