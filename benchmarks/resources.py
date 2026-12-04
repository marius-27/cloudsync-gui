"""Sample Linux CPU and resident memory for a command and its process tree.

Example: python -m benchmarks.resources --output /tmp/measurement.json -- command
Measurements are sampled estimates; see benchmarks/README.md for limitations.
"""

import argparse
import json
import math
import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict


class Result(TypedDict):
    format: int
    wall_seconds: float
    sampled_cpu_seconds: float
    average_cpu_percent_one_core: float
    peak_summed_rss_bytes: int
    peak_process_count: int
    sample_count: int
    sample_interval_seconds: float
    command_exit_code: int


@dataclass(frozen=True, slots=True)
class Process:
    pid: int
    parent: int
    started_ticks: int
    cpu_ticks: int
    resident_bytes: int

    @property
    def identity(self) -> tuple[int, int]:
        return self.pid, self.started_ticks


def parse_stat(text: str, page_size: int) -> Process:
    """Read fields of /proc/PID/stat, including commands with parentheses."""
    left, right = text.index("("), text.rindex(")")
    pid = int(text[:left].strip())
    fields = text[right + 1 :].split()
    return Process(
        pid=pid,
        parent=int(fields[1]),
        started_ticks=int(fields[19]),
        cpu_ticks=int(fields[11]) + int(fields[12]),
        resident_bytes=max(0, int(fields[21])) * page_size,
    )


def read_processes(proc: Path, page_size: int) -> dict[int, Process]:
    """Read a snapshot, tolerating processes that end during collection."""
    processes = {}
    for directory in proc.iterdir():
        if not directory.name.isdigit():
            continue
        try:
            process = parse_stat((directory / "stat").read_text(), page_size)
        except OSError, ValueError, IndexError:
            continue
        processes[process.pid] = process
    return processes


def descendants(root: int, processes: dict[int, Process]) -> list[Process]:
    if root not in processes:
        return []
    children: dict[int, list[int]] = {}
    for process in processes.values():
        children.setdefault(process.parent, []).append(process.pid)
    found = []
    pending = [root]
    seen: set[int] = set()
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        found.append(processes[pid])
        pending.extend(children.get(pid, ()))
    return found


@dataclass(slots=True)
class Sampler:
    ticks_per_second: int
    cpu_ticks: int = 0
    peak_rss_bytes: int = 0
    peak_processes: int = 0
    samples: int = 0
    previous: dict[tuple[int, int], int] | None = None

    def add(self, processes: list[Process]) -> None:
        current = {item.identity: item.cpu_ticks for item in processes}
        if self.previous is not None:
            self.cpu_ticks += sum(
                max(0, ticks - self.previous[identity])
                for identity, ticks in current.items()
                if identity in self.previous
            )
        self.previous = current
        self.peak_rss_bytes = max(
            self.peak_rss_bytes, sum(item.resident_bytes for item in processes)
        )
        self.peak_processes = max(self.peak_processes, len(processes))
        self.samples += 1

    def result(self, elapsed: float, exit_code: int, interval: float) -> Result:
        cpu_seconds = self.cpu_ticks / self.ticks_per_second
        return {
            "format": 1,
            "wall_seconds": elapsed,
            "sampled_cpu_seconds": cpu_seconds,
            "average_cpu_percent_one_core": 100 * cpu_seconds / elapsed
            if elapsed
            else 0,
            "peak_summed_rss_bytes": self.peak_rss_bytes,
            "peak_process_count": self.peak_processes,
            "sample_count": self.samples,
            "sample_interval_seconds": interval,
            "command_exit_code": exit_code,
        }


def measure(command: list[str], interval: float) -> Result:
    if not command or not math.isfinite(interval) or interval <= 0:
        raise ValueError("A command and a positive sampling interval are required")
    page_size = int(os.sysconf("SC_PAGE_SIZE"))
    sampler = Sampler(ticks_per_second=int(os.sysconf("SC_CLK_TCK")))
    start = time.monotonic()
    process = subprocess.Popen(command)
    while True:
        sampler.add(descendants(process.pid, read_processes(Path("/proc"), page_size)))
        try:
            exit_code = process.wait(timeout=interval)
            break
        except subprocess.TimeoutExpired:
            pass
    return sampler.result(time.monotonic() - start, exit_code, interval)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, required=True, help="new JSON file")
    parser.add_argument(
        "--interval", type=float, default=0.25, help="seconds (default 0.25)"
    )
    parser.add_argument("command", nargs=argparse.REMAINDER, help="command after --")
    args = parser.parse_args()
    command: list[str] = args.command
    if command[:1] == ["--"]:
        command = command[1:]
    if not command or not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("a command and a positive --interval are required")
    # Claim the output before starting the command; never overwrite a result.
    with args.output.open("x", encoding="utf-8") as output:
        result = measure(command, args.interval)
        json.dump(result, output, indent=2)
        output.write("\n")
    print(f"Measurement written to {args.output}")
    return result["command_exit_code"]


if __name__ == "__main__":
    raise SystemExit(main())
