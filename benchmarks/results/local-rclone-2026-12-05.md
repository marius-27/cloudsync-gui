# Local rclone tooling baseline — 2026-12-05

These are **local tmpfs copy measurements**, not CloudSync GUI, OneDrive,
Google Drive or cross-application benchmark results. They show that the dataset,
sampler and verifier can be used together. The two profiles differ in both
file count and payload size; the measurements do not isolate the effect of
file count and cannot establish a cloud performance comparison.

## Environment and method

- CachyOS, Linux `7.3.7-2-cachyos`, x86-64; AMD Ryzen 7 4800HS; approximately
  15 GiB RAM. Both source and destination were temporary directories on tmpfs.
- rclone v1.76.0, local backend; no account or network transfer. Each trial
  used a new, empty destination. Source data was generated immediately before
  the three trials of each profile, so cache state was not controlled.
- Three runs of `small-1000`, then three of `small-10000`; this fixed order was
  not randomized. Each run invoked `rclone copy` with a null config and JSON
  per-file logging enabled. Wall time includes process startup and logging.
- The sampler used a 0.02-second interval. It measured rclone and observed
  descendants, not CloudSync GUI. These runs are short: sampled CPU and peak
  RSS can miss substantial activity; summed RSS can double-count shared pages.
- After timing, each destination passed the manifest's path, size and SHA-256
  checks. The rclone log reported exactly the expected file and byte counts in
  every run. Verification and dataset generation were outside the timed
  interval; each verification occurred before the next trial.

## Observed wall time

| Profile | Files / payload | Trial times (s) | Median (s) | Range (s) |
| --- | --- | --- | ---: | --- |
| small-1000 | 1,000 / 4,096,000 bytes | 0.098, 0.099, 0.098 | 0.098 | 0.098–0.099 |
| small-10000 | 10,000 / 40,960,000 bytes | 0.503, 0.475, 0.475 | 0.475 | 0.475–0.503 |

Times above are rounded to milliseconds; the median and range use the recorded
unrounded values, then are rounded. The individual measurements, file counts,
byte counts, manifest hashes and sampled resources are in
[local-rclone-2026-12-05.json](local-rclone-2026-12-05.json). Three runs are a
small descriptive sample, with no statistical significance claimed.

To repeat the local procedure on Linux with rclone installed, from the project
root run:

```sh
uv run python -m benchmarks.local_baseline --output /tmp/cloudsync-local-results.json
```

The output path must not already exist. Synthetic datasets, rclone logs and
copies are created in a temporary directory under `/tmp` and removed when the
run ends. The output records the observed filesystem type. A failed run can
leave an empty or incomplete output file. Results on another machine or
filesystem are separate observations, not a replication of identical conditions.
