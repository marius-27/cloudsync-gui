# Google Drive `small-1000` measurement — 2026-12-05

One real upload and one real download of the `small-1000` profile through
CloudSync GUI, using a dedicated Google test account and **rclone's shared
OAuth client**, the application's default. These are **single observations**,
not repeated trials. No other profile, OAuth client or application was
measured.

## Environment and method

- CachyOS, Linux `7.3.7-2-cachyos`, x86-64; AMD Ryzen 7 4800HS; approximately
  15 GiB RAM; local folders on btrfs.
- CloudSync GUI 0.3.0.dev0 run from source at commit `dcf0252`, with rclone
  v1.76.0 as its engine.
- Network, measured once during the upload: 339–489 Mbit/s download and
  267 Mbit/s upload to public speed-test servers, 33 ms ping, and about 212 ms
  for a complete HTTPS request to `www.googleapis.com` (mean of five). Network
  conditions were not otherwise controlled.
- Dataset: the same `small-1000` profile as the
  [OneDrive measurement](onedrive-small-1000-2026-12-05.md): 1,000 files of
  4,096 bytes (4,096,000 bytes); manifest SHA-256 `51581c71…6919`. The test
  account's Drive was empty before the upload.
- **Upload:** an account set to *Upload only* (an rclone copy to the Drive
  root) used the generated `data/` folder. **Download:** a second account entry
  for the same test account, set to *Download only*, used a new, empty local
  folder. Each entry was added and signed in during its measured session, and
  each run started from an explicit **Start** in the application.
- The application ran under `benchmarks.resources` (0.25-second interval) for
  the whole session. The synchronization interval is the time between the
  `sync.started` and `sync.completed` events in the application's activity
  history; it includes rclone startup and listing.
- After the download, `benchmarks.verify` compared the downloaded folder with
  the original manifest outside the timed interval.

## Results

| Direction | Files reported | Sync interval (s) | Session (s) | Sampled CPU (s) | Peak summed RSS (MiB) | Verification |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Upload | 1,000 uploaded | 2,343.8 | 2,493.5 | 17.60 | 239.6 | — |
| Download | 1,000 downloaded | 908.6 | 989.5 | 5.53 | 270.6 | all 1,000 files match |

- The upload averaged about 0.43 files per second, roughly 2.3 seconds per
  file, while a single HTTPS request to the Google API took about 0.2 seconds
  and the payload would need well under a second at the measured upload
  bandwidth. The time is therefore not explained by this connection's
  bandwidth or latency. rclone documents that Google Drive rate-limits file
  operations; the shared client's contribution was not isolated, because no
  run with a separate OAuth client was made.
- Low sampled CPU during long intervals indicates that the processes mostly
  waited. Session values include the interactive sign-in.
- Verification found no missing, extra, changed or unsafe entries: paths,
  sizes and SHA-256 hashes matched. It does not check cloud metadata,
  modification times or empty directories.
- The activity history reported 4,608,492 bytes transferred for the upload
  and 4,095,738 for the download. The application parses these from rclone's
  rounded statistics. The upload figure exceeds the payload by about 0.5 MB;
  retransmissions are a possible cause but were not confirmed, because the
  rclone log was not retained.

The OneDrive measurement of the same profile, on the same day and machine,
took 221.3 s to upload and 118.7 s to download. That is a single observation
per provider, under uncontrolled network conditions, and it compares the
providers as used by this application, not the engines or services in
general.

Event times, intervals, sampler output and network figures are in
[google-drive-small-1000-2026-12-05.json](google-drive-small-1000-2026-12-05.json).
The procedure is in [../google-drive.md](../google-drive.md) and the reporting
rules in [../methodology.md](../methodology.md).

## Observed limitation

During every session rclone warned that its shared Google Drive client ID
"is being retired and will stop working during 2026". The application's
default Google sign-in depends on that client.
