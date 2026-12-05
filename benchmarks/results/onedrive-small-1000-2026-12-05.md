# OneDrive `small-1000` measurement — 2026-12-05

One real upload and one real download of the `small-1000` profile through
CloudSync GUI, using a dedicated OneDrive test account. These are **single
observations**, not repeated trials, and no other profile or application was
measured. They do not establish typical OneDrive performance or a comparison.

## Environment and method

- CachyOS, Linux `7.3.7-2-cachyos`, x86-64; AMD Ryzen 7 4800HS; approximately
  15 GiB RAM; local folders on btrfs. Home network connection; bandwidth,
  latency and other traffic were not measured or controlled.
- CloudSync GUI 0.3.0.dev0 run from source at commit `736fa3b`, with
  OneDrive Client for Linux v2.5.12 as its engine.
- Dataset: `small-1000`, 1,000 files of 4,096 bytes (4,096,000 bytes) in
  nested directories with Unicode names; manifest SHA-256 `51581c71…6919`.
- The test account initially contained only Microsoft's default items. The
  application synchronizes the account's root folder. The default files and
  empty folders were deleted before the download; the locked Personal Vault
  remained.
- **Upload:** an account set to *Upload only* used the generated `data/`
  folder. **Download:** a second account entry for the same test account, set
  to *Download only*, used a new, empty local folder. Each run started from an
  explicit **Start** in the application.
- The application ran under `benchmarks.resources` (0.25-second interval) for
  the whole session. The synchronization interval is the time between the
  `sync.started` and `sync.completed` events in the application's activity
  history. It includes engine startup and scanning, so it is not a network
  transfer time.
- After the download, `benchmarks.verify` compared the downloaded folder with
  the original manifest outside the timed interval.

## Results

| Direction | Files reported | Sync interval (s) | Session (s) | Sampled CPU (s) | Peak summed RSS (MiB) | Verification |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Upload | 1,000 uploaded | 221.3 | 280.0 | 24.37 | 179.4 | — |
| Download | 1,000 downloaded | 118.7 | 389.4 | 16.06 | 202.2 | all 1,000 files match |

- The download session also included adding the second account and its
  interactive browser sign-in, so its session time and CPU are not comparable
  with the upload session. Session CPU and RSS cover the application and the
  OneDrive engine for the whole session, not only the transfer.
- Verification found no missing, extra, changed or unsafe entries: paths,
  sizes and SHA-256 hashes matched. It does not check cloud metadata,
  modification times or empty directories.
- With 4 MiB of payload, the times are dominated by per-file and per-folder
  requests, not bandwidth. Larger profiles were not measured.

Event times, intervals and sampler output are in
[onedrive-small-1000-2026-12-05.json](onedrive-small-1000-2026-12-05.json).
The procedure is in [../onedrive.md](../onedrive.md) and the reporting rules in
[../methodology.md](../methodology.md).

## Observed application issues

- After a restart, the account card showed *Last sync: never* although the
  activity history recorded the completed synchronization; the time is not
  kept across restarts.
- Right after a successful sign-in, the card showed *This account is not
  signed in yet* until the application was restarted.
