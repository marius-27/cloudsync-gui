# Simultaneous OneDrive and Google Drive benchmark

Status: **one simultaneous upload session and one download session of
`small-1000` measured**; see
[results/simultaneous-small-1000-2026-12-05.md](results/simultaneous-small-1000-2026-12-05.md).
Repeated trials and other profiles have not been measured. It requires a dedicated test account and a separate remote test
folder for each provider. Do not use personal folders or point both services
at the same local directory.

## Prepare

Generate a dataset for each provider into different, new local directories:

```sh
uv run python -m benchmarks.dataset small-1000 /tmp/cloudsync-benchmark-one
uv run python -m benchmarks.dataset small-1000 /tmp/cloudsync-benchmark-google
```

Each manifest remains outside its `data/` folder. Configure the dedicated
OneDrive and Google Drive test accounts and choose their respective `data/`
directories and independent remote test folders. Check paths, direction and
account identities before starting. Use identical profiles for comparisons,
keeping all other workload and environment details documented.

## Measure

Start the application under the sampler, using a fresh result path:

```sh
uv run python -m benchmarks.resources --output /tmp/cloudsync-both.json --interval 0.25 -- cloudsync-gui
```

Start both transfers and record each one's start time, completion time,
outcome and measured byte count. Confirm their transfer intervals really
overlap; if one finishes before the other starts, the run is not a simultaneous
transfer measurement. Record application and engine versions, profile,
filesystem, machine and network conditions. Close the application normally
when both transfers are complete and repeat under comparable conditions.

The JSON covers the entire session, including idle and setup. Its CPU and RSS
are sampled totals across the observed process tree, not per-provider values;
short processes or peaks can be missed, and summed RSS can double-count shared
memory. It cannot by itself prove that the two transfers overlapped or supply
per-provider throughput. See [README.md](README.md) for all limitations.

For data integrity, download each provider's test data to its own initially
empty local directory, wait for the transfer to stop, and compare each directory
against its corresponding manifest using `python -m benchmarks.verify`. Refer
to the individual [OneDrive](onedrive.md) and [Google Drive](google-drive.md)
procedures. Keep upload, download, conflicts, renames, deletions and offline
recovery as separate experiments. Do not infer cloud performance from local
simulations.

## Local integration test

`tests/integration/test_benchmark_simultaneous.py` samples an existing
application integration scenario where a simulated OneDrive client and real
rclone operate together; rclone uses a local folder as a Drive stand-in. The
underlying scenario checks concurrent activity and clean shutdown. This tests
the sampler's process-tree integration without cloud accounts; its timings and
resource figures are not cloud benchmark results.
