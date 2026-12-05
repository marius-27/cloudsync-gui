# OneDrive benchmark procedure

Status: **one upload and one download of `small-1000` measured**; see
[results/onedrive-small-1000-2026-12-05.md](results/onedrive-small-1000-2026-12-05.md).
Other profiles and repeated trials have not been measured.
Run it only with a dedicated test account and remote folder, not a folder with
personal files. Record the machine, filesystem, application and OneDrive client
versions, network conditions, profile, direction and every run's start and end
time. Repeat measurements under comparable conditions; report individual runs
and failures, not just the fastest result.

## Prepare a dataset

Generate each profile in a new directory outside any existing synchronization
folder. Keep the manifest outside the folder synchronized to OneDrive:

```sh
uv run python -m benchmarks.dataset small-1000 /tmp/cloudsync-benchmark-one
```

This produces `/tmp/cloudsync-benchmark-one/data/` and a separate
`manifest.json`. The profile definitions and resource sampler's limitations are
in [README.md](README.md). Use a new local directory and remote test folder for
each run. Do not copy tokens or configuration into the dataset.

## Measure upload and download

1. Configure a dedicated OneDrive test account and test remote folder in the
   application. Use the generated `data/` as the local test folder for upload.
   Verify the configured local and remote paths before starting a transfer.
2. Start the application under the resource sampler with a fresh output file:

   ```sh
   uv run python -m benchmarks.resources --output /tmp/onedrive-upload.json --interval 0.25 -- cloudsync-gui
   ```

3. Record when the transfer starts and finishes, whether it succeeds, the exact
   profile and the application's transfer statistics. Close the application
   normally after the run. The JSON covers the **entire application session**,
   including setup and idle time; its wall time is not the transfer duration.
   Resource usage is sampled and may miss brief processes and spikes.
4. Verify the uploaded files by downloading into a different, initially empty
   local directory via the dedicated test account. Avoid bidirectional or
   deletion operations on directories that contain anything to preserve.
   Record download timing separately under the same conditions.
5. After the download is complete and the client is no longer writing files,
   check the downloaded payload against the original manifest. The second
   argument is the directory containing the downloaded files, not its parent:

   ```sh
   uv run python -m benchmarks.verify /tmp/cloudsync-benchmark-one/manifest.json /path/to/downloaded/data
   ```

   Exit code 0 means file paths, sizes and SHA-256 hashes match; code 1 means
   discrepancies, and code 2 means verification could not run. This checks
   file contents and paths, not cloud metadata, file modification times or
   empty directories. It does not write to the dataset.

Do not treat transferred bytes divided by whole-session wall time as network
throughput. Report a transfer rate only when the interval and actual bytes
transferred for that interval are known; a matching final dataset does not
prove every payload byte was transferred during that particular run. Renames,
conflicts, deletions and offline recovery are separate scenarios and are not
covered by this upload/download procedure.
