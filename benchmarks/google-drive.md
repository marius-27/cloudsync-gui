# Google Drive benchmark procedure

Status: **one upload and one download of `small-1000` measured with rclone's
shared OAuth client**; see
[results/google-drive-small-1000-2026-12-05.md](results/google-drive-small-1000-2026-12-05.md).
Other profiles, OAuth clients and repeated trials have not been measured.
Use a dedicated Google account and remote test folder, separate from documents
that need to be preserved. Record the machine, filesystem, application and
rclone versions, network conditions, dataset profile, direction and timing for
each run. Repeat under comparable conditions and report failures as well as
successful measurements.

## Prepare a dataset

Generate a profile in a new directory outside any existing synchronization
folder. Keep the manifest outside the directory synchronized to Google Drive:

```sh
uv run python -m benchmarks.dataset small-1000 /tmp/cloudsync-benchmark-google
```

This produces `/tmp/cloudsync-benchmark-google/data/` and a separate
`manifest.json`. Use a new local directory and remote test folder for each run.
The [dataset and sampling guide](README.md) defines the profiles and explains
sampling limitations. Never include account configurations or credentials in
the test data.

## Measure upload and download

1. Configure the dedicated Google Drive test account and a remote test folder
   in the application. For an upload run, choose the generated `data/` as the
   local folder. Check both paths and choose the intended synchronization
   direction before starting.
2. Start the application under the sampler with a fresh output file:

   ```sh
   uv run python -m benchmarks.resources --output /tmp/google-upload.json --interval 0.25 -- cloudsync-gui
   ```

3. Record the transfer start and completion times, outcome, profile and
   application's transfer statistics. Close the application normally after
   the run. The JSON covers the whole application session, including idle and
   setup; its wall time is not the transfer duration. Sampled resource figures
   can miss brief processes and spikes.
4. Download the remote test data into a **different, initially empty** local
   folder, using the dedicated test account. Measure and record the download
   separately. Avoid bidirectional or deletion operations on directories that
   contain anything to preserve.
5. Once the client has stopped writing, verify the downloaded files against
   the original manifest:

   ```sh
   uv run python -m benchmarks.verify /tmp/cloudsync-benchmark-google/manifest.json /path/to/downloaded/data
   ```

   Exit code 0 means file paths, sizes and SHA-256 hashes match; code 1 means
   discrepancies, and code 2 means verification could not run. The check does
   not verify cloud metadata, modification times or empty directories.

Report a transfer rate only when the measurement interval and actual bytes
transferred during that interval are known. A matching final dataset does not
prove every byte was transferred in that run. Renames, conflicts, deletions,
offline recovery, Google-native documents and duplicate cloud names require
separate scenarios.

## Local integration test

`tests/integration/test_benchmark_rclone_local.py` uses a real rclone binary to
copy synthetic files between temporary local folders and back, with isolated
configuration, then verifies their contents. It does **not** connect to Google
Drive, exercise the Google provider or produce cloud performance results.
