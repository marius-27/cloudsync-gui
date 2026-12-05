# Simultaneous OneDrive and Google Drive `small-1000` measurement — 2026-12-05

One upload session and one download session in which CloudSync GUI ran a
OneDrive and a Google Drive transfer at the same time, using the dedicated test
accounts from the single-provider measurements. These are **single
observations**; they show that the two transfers overlapped and completed
correctly, not how much one provider slows the other.

## Environment and method

- Same machine, application build (commit `e2a3028`), engines and test
  accounts as the [OneDrive](onedrive-small-1000-2026-12-05.md) and
  [Google Drive](google-drive-small-1000-2026-12-05.md) measurements.
  Google Drive used rclone's shared OAuth client. Network conditions were not
  controlled.
- **Workload:** a new `small-1000` dataset (1,000 files, 4,096,000 bytes) was
  placed in a `sim-1/` subfolder of each provider's existing *Upload only*
  folder. Those folders already held the 1,000 files uploaded earlier, so each
  engine also checked 1,000 unchanged files. This differs from the
  single-provider runs, which started with empty cloud storage.
- **Upload session:** the two upload accounts were started one second apart
  with their own **Start** buttons; the download accounts were not running.
- **Download session:** the two *Download only* accounts from the
  single-provider runs, whose folders already held the earlier download, were
  started one second apart; the upload accounts were not running.
- The application ran under `benchmarks.resources` (0.25-second interval).
  Each provider's interval runs from its `sync.started` event to the
  `sync.completed` event reporting its 1,000 files. The overlap is the time
  during which both intervals were open.
- After the download session, each provider's downloaded `sim-1/` folder was
  compared with its manifest using `benchmarks.verify`.

## Results

| Session | OneDrive interval (s) | Google Drive interval (s) | Overlap (s) | Session (s) | Sampled CPU (s) | Peak summed RSS (MiB) | Peak processes |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Upload | 248.6 | 2,287.5 | 247.6 | 2,335.5 | 36.46 | 357.4 | 5 |
| Download | 124.3 | 1,024.9 | 123.4 | 1,044.8 | 22.25 | 351.1 | 5 |

- In both sessions the OneDrive transfer ran entirely while the Google Drive
  transfer was in progress, apart from the first second.
- Verification of both downloaded `sim-1/` folders found no missing, extra,
  changed or unsafe entries.
- Session CPU and RSS are totals for the application, the OneDrive engine
  and rclone processes; they cannot be split by provider. After its first
  completed synchronization, the running OneDrive engine reported further
  periodic checks without changes until the session ended.
- The single-provider runs took 221.3 s (OneDrive) and 2,343.8 s (Google
  Drive) to upload, and 118.7 s and 908.6 s to download. Because the workloads
  differ (unchanged files were also checked) and each figure is a single run
  under uncontrolled network conditions, the differences are not attributed to
  running the providers simultaneously.

Event times, intervals, overlaps and sampler output are in
[simultaneous-small-1000-2026-12-05.json](simultaneous-small-1000-2026-12-05.json).
The procedure is in [../simultaneous.md](../simultaneous.md).
