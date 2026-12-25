# Security and synchronization limitations

CloudSync GUI is a desktop interface for two external synchronization engines:
the [OneDrive Client for Linux](https://github.com/abraunegg/onedrive)
(2.5.0 or newer) for OneDrive and [rclone](https://rclone.org/) (1.66.0 or
newer) for Google Drive. It configures, starts, stops and monitors those
engines; the transfers themselves, and much of the behavior described below,
belong to the engines and the cloud services. Read this page before relying on
the application for important data. The [user guide](user-guide.md) describes
the features mentioned here.

## Security

### Sign-in data

- **Google Drive:** when a supported system keyring (Secret Service) is
  available, each account's rclone configuration, which contains its sign-in
  token, is encrypted with a per-account password kept in the keyring. Without
  a usable keyring the application warns that the configuration is stored
  unencrypted, in a file readable only by your user.
- **OneDrive:** the OneDrive client keeps its own token in the account's
  configuration directory. The application creates that directory readable only
  by your user, but the token itself is not encrypted by the application.
- The application's own files are created with owner-only permissions
  (`0600` for files, `0700` for directories) under the XDG configuration, state,
  cache and data directories. Anyone who can act as your user account, such as a
  process you run or someone with your session, can read these tokens. Keep
  your user account and backups of these directories protected.

### Access granted to the services

- Google Drive accounts set to two-way or *Upload only* request rclone's full
  Drive scope (`drive`), which allows access to every file in that Drive.
  *Download only* accounts request the read-only scope (`drive.readonly`).
  Only the folders you choose are synchronized, but the token itself is not
  limited to them.
- OneDrive accounts use the access the OneDrive client requests for the
  signed-in account.
- **Removing an account** deletes the application's local sign-in data and
  settings. For Google Drive, the removal dialog can also revoke the
  application's access. The OneDrive client cannot revoke its own access; use
  the Microsoft account's app-permissions page instead, as the dialog explains.

### Google's shared OAuth client

By default, Google Drive sign-in uses rclone's shared OAuth client. rclone
reports that this client **is being retired and will stop working during
2026**, and Google rate-limits it heavily: in the project's
[measurements](../benchmarks/results/comparison-2026-12-05.md) an upload of
1,000 small files took about 39 minutes, against under 4 minutes for OneDrive.
Create your own free OAuth client (application type *Desktop app*) and enter
it when adding the account; existing accounts must be added again to use it.

### Data protection

- Files are transferred over the services' encrypted connections, but the
  application adds no end-to-end or client-side encryption: the services can
  read the files you store there.
- A synchronization folder cannot be, contain or lie inside the XDG
  configuration, state, cache or data directories, which hold sign-in data for
  this and other programs. This prevents, for example, synchronizing the whole
  home folder. Other sensitive folders are not detected; choose folders
  deliberately.
- **File → Export Logs…** tries to omit known credentials, but the export can
  still contain file names, paths and other personal information. Review it
  before sharing.

## Synchronization

### Deletions and data loss

- **Two-way synchronization propagates deletions** in both directions. A
  folder emptied by mistake, or a disk that is not mounted, could otherwise
  delete online files. The application refuses to synchronize an emptied
  folder that previously held files without asking, and does not run an
  account whose recorded mount point is missing. These checks are not
  guarantees against every unwanted change.
- **Deletion limits are provider-specific.** The OneDrive client counts a
  deleted folder and its direct children, not every individual file deletion;
  Google Drive's two-way limit is a percentage. A run stopped by a limit
  should be inspected on both sides before any override.
- *Upload only* never deletes online files, and *Download only* never changes
  online files, but both can still add or replace files at their destination.
- Google Drive backups of replaced or deleted files are kept under
  `~/.local/share/cloudsync-gui/backups/`; they are not removed with the
  account; **File → Backups…** lists them and can restore them or move them
  to the desktop's trash. For OneDrive, the client keeps a `safeBackup` copy
  of a local file in some conflicts; the same window lists these copies but
  leaves them to the conflicts window. Otherwise use the service's recycle bin
  and version history, which the application does not show; **Online Version
  History…** in the same window explains where they are and opens the
  service's website. **None of these
  replaces an independent backup.**

### Service and engine behavior

- **Google Drive:** Google Docs, Sheets and Slides are exported to local files
  in a chosen format and are not written back as native documents. A local
  rename or move of an exported document in a two-way account can delete the
  online original. Google Drive allows duplicate names, which the engine may
  ignore. Shortcuts usually refer to their targets.
- **OneDrive:** Personal Vault and OneNote notebooks are not synchronized.
  Names that violate OneDrive's rules cannot be uploaded.
- Two-way Google Drive synchronization runs on a schedule and after detected
  local changes; it is not instantaneous. OneDrive runs continuously while the
  account is started, but online changes arrive at the next periodic check.
- **File → Check Compatibility…** and **Help → Cloud Service Limitations…**
  report known problems, but they do not scan everything; the warnings the
  application shows cover only what an engine reports during a run.
- Service quotas, API limits and permissions can delay or prevent transfers.
  Synchronizing many small files is slow on both services because each file
  needs its own requests.

### Application behavior

- Synchronization happens only while CloudSync GUI is running and the account
  is started. Accounts can start automatically when the application starts,
  and the application can start at login, but both are off by default.
- When a system tray is available, closing the window keeps the application
  running in the tray; use **File → Quit** to exit.

## Platform

- Linux only, with x86-64 AppImage builds. Flatpak is
  [not supported](flatpak-compatibility.md). Desktop support is described in
  [Supported desktop environments](desktop-environments.md).
- Performance figures in this repository come from single runs on one machine
  and network; see the [benchmark methodology](../benchmarks/methodology.md).
