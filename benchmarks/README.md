# Benchmark datasets

Generate a synthetic dataset in a **new** directory, from the project root:

```sh
uv run python -m benchmarks.dataset small-1000 /tmp/cloudsync-benchmark-small
```

The destination must not already exist. The generator creates a `data/`
directory containing the files and a separate `manifest.json` listing paths,
byte sizes and SHA-256 hashes. Synchronize **only `data/`** when measuring the
file count and payload size. A failed or interrupted generation may leave an
incomplete output directory; inspect and remove it yourself before retrying.
The generator never removes or replaces an existing destination.

| Profile | Files | Bytes per file | Payload |
| --- | ---: | ---: | ---: |
| `small-1000` | 1,000 | 4,096 | 3.91 MiB |
| `small-10000` | 10,000 | 4,096 | 39.06 MiB |
| `medium-100` | 100 | 1,048,576 | 100 MiB |
| `large-1` | 1 | 134,217,728 | 128 MiB |

Names and content are deterministic across runs. They include nested folders
and Unicode names; the data is generated from a fixed seed and is intended to
be difficult to compress. Each file has a fixed modification time of
2024-01-01 UTC. The manifest is outside the payload and its own modification
time is not fixed. Use the same profile and preserve file times when comparing
clients; record the actual system, filesystem, network, engines and versions.

Use a dedicated test account and a separate remote folder for each run. These
inputs do not perform synchronization, introduce conflicts, rename or delete
files, simulate network interruptions or establish performance results; those
scenarios need separate controlled procedures.

## Resource sampling

On Linux, run a command under the sampler and close it normally when the run
is finished. For example, from a project environment:

```sh
uv run python -m benchmarks.resources --output /tmp/cloudsync-resources.json --interval 0.25 -- cloudsync-gui
```

The output must be a new file. The tool starts the specified command and
samples it and its descendants through `/proc` until the command exits. It
writes wall time, sampled CPU seconds, average sampled CPU as a percentage of
one core (which can exceed 100%), peak summed resident set size (RSS), peak
observed process count, sampling interval and command exit code. It does not
record command arguments. Standard output and errors remain attached to the
terminal.

These are **sampled estimates**, not complete accounting: short-lived
processes and CPU consumed before the first or after the final observation can
be missed. CPU for a process first seen in a sample is counted only in later
samples; the result is therefore a lower bound. Summed RSS can count shared
memory more than once, and its peak can miss short spikes. Detached or
reparented processes may escape the tree. Record the interval and use the
same settings and workload when comparing runs; do not compare this RSS
directly with measurements made by a different method. The tool does not
include the sampler process itself. It preserves an existing output file; a
failed launch or interruption can leave an empty or incomplete new file.

## Verify a downloaded payload

Use the original manifest to check an independently downloaded `data/` folder:

```sh
uv run python -m benchmarks.verify /path/to/original/manifest.json /path/to/downloaded/data
```

The command reports missing, extra, changed and unsafe symbolic-link entries;
it reads files and does not change them. The [OneDrive procedure](onedrive.md)
describes a real upload/download run. One upload and one download of
`small-1000` have been [measured](results/onedrive-small-1000-2026-12-05.md);
other profiles and repetitions have not.

The [Google Drive procedure](google-drive.md) also requires a dedicated test
account. One upload and one download of `small-1000` have been
[measured](results/google-drive-small-1000-2026-12-05.md). A local integration
test exercises the tooling with real rclone and local folders only; it is not a
Google Drive benchmark.

The [simultaneous-transfer procedure](simultaneous.md) describes how to measure
both providers together. One simultaneous upload and download session of
`small-1000` has been
[measured](results/simultaneous-small-1000-2026-12-05.md). Its local
integration test uses a simulated OneDrive client and local rclone, not cloud
services.

The [benchmark methodology](methodology.md) defines measurement boundaries,
controls, repetition and reporting. It does not contain measured results.

A [local rclone tooling baseline](results/local-rclone-2026-12-05.md) records
actual tmpfs copies. It is not a cloud or application comparison.

The [measured comparison](results/comparison-2026-12-05.md) brings the
results together. It compares providers, directions and simultaneous
operation within CloudSync GUI; other applications were not measured.
