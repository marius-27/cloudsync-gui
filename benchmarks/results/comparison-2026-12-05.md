# Measured comparison — 2026-12-05

This page compares the measurements collected on 2026-12-05. Every cloud
figure is a **single run** of the `small-1000` profile (1,000 files of 4,096
bytes) through CloudSync GUI on one machine, under an uncontrolled home
network. The figures describe what was observed, not typical performance,
and no statistical significance is claimed. The per-run reports contain the
environment, method and limitations:

- [OneDrive](onedrive-small-1000-2026-12-05.md)
- [Google Drive](google-drive-small-1000-2026-12-05.md) (rclone's shared OAuth client)
- [Both simultaneously](simultaneous-small-1000-2026-12-05.md)
- [Local rclone tooling baseline](local-rclone-2026-12-05.md) (tmpfs, no network)

## Synchronization intervals

From the `sync.started` event to the `sync.completed` event reporting the
1,000 files; engine startup and scanning are included.

| Scenario | OneDrive (s) | Google Drive (s) |
| --- | ---: | ---: |
| Upload, provider alone, empty cloud storage | 221.3 | 2,343.8 |
| Download, provider alone, empty local folder | 118.7 | 908.6 |
| Upload, both providers simultaneously¹ | 248.6 | 2,287.5 |
| Download, both providers simultaneously¹ | 124.3 | 1,024.9 |

¹ In the simultaneous sessions each engine also checked 1,000 files that
were already synchronized, so the workload differs from the single-provider
runs. The OneDrive transfer overlapped the Google Drive transfer for 247.6 s
(upload) and 123.4 s (download), all but the first second of each.

All downloaded data — 1,000 files per provider alone and 1,000 per provider
in the simultaneous session — matched the original manifests by path, size
and SHA-256.

## Observations

- **Between providers:** with this application, engine versions and Google's
  shared OAuth client, Google Drive took about 10.6 times as long as OneDrive
  to upload and 7.7 times as long to download the same files. The Google
  upload averaged about 2.3 s per file, against about 0.2 s for one HTTPS
  request to the Google API and well under a second for the whole payload at
  the measured 267 Mbit/s upload bandwidth; the delay is therefore not
  explained by this network's bandwidth or latency. rclone documents Google
  Drive's rate limiting of file operations. A run with a separate OAuth
  client, which would show how much the shared client contributed, was not
  made.
- **Upload against download:** the download took 54% of the upload time for
  OneDrive and 39% for Google Drive.
- **Alone against simultaneously:** both transfers completed correctly while
  overlapping. The differences from the single-provider runs (+27.3 s and
  −56.3 s for the uploads, +5.6 s and +116.3 s for the downloads) cannot be
  separated from the different workloads and uncontrolled network
  conditions, so they are not attributed to simultaneity.
- **Against local copying:** rclone copied the same profile between two tmpfs
  folders in a median of 0.098 s. The cloud intervals are three to four orders
  of magnitude longer, which shows that per-file service requests, not local
  file handling, dominate the cloud runs.
- **Resources:** across whole sessions (including idle time and interactive
  sign-in where noted), the peak summed RSS of the application and its engines
  was 179–271 MiB with one provider and at most 357 MiB with both, with at most
  five processes. Sampled CPU stayed low, below 9% of one core averaged over
  each session.

## Not measured

- **Other applications.** The comparison candidates named in the
  [methodology](../methodology.md) were not measured. The planned comparison
  with OneDriveGUI and with rclone used directly from the command line was
  not carried out: the dedicated test accounts were closed after the
  CloudSync GUI measurements, by the project owner's decision. No claim is
  made about CloudSync GUI's performance relative to any other client.
- Repeated trials, the `small-10000`, `medium-100` and `large-1` profiles,
  bandwidth-bound transfers, a separate Google OAuth client, conflicts,
  renames, deletions and offline recovery.

## Limitation found

rclone warned during every Google Drive session that its shared Google Drive
client ID "is being retired and will stop working during 2026". The
application's default Google sign-in depends on that client.
