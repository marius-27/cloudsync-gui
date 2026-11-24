# CloudSync GUI: Requirements

CloudSync GUI is a free, open-source Linux desktop application for managing and
synchronizing files with Microsoft OneDrive and Google Drive from a single
graphical interface. It is inspired by OneDriveGUI and aims to be a free
alternative to Insync.

The application does not implement its own synchronization engine. It
orchestrates existing, proven engines:

| Service      | Engine                                      |
|--------------|---------------------------------------------|
| OneDrive     | [onedrive](https://github.com/abraunegg/onedrive) (abraunegg) |
| Google Drive | [rclone](https://rclone.org/) and `rclone bisync` |

## Scope of version 1.0

- OneDrive and Google Drive, with multiple accounts per service.
- Automatic bidirectional synchronization.
- Files available offline.
- Selective synchronization.
- Transfer monitoring and history.
- Everyday use without a terminal.

Other providers (Dropbox, Nextcloud, WebDAV, S3, ...), on-demand file access
and a custom sync engine are out of scope until after 1.0.

## Target platform

- Primary: CachyOS / Arch Linux.
- Desktop environments: KDE Plasma, GNOME, COSMIC.
- Display servers: Wayland and X11.

## Functional requirements

| ID    | Area                       | Summary |
|-------|----------------------------|---------|
| FR-01 | Account management         | Connect, rename, re-authenticate and disconnect multiple OneDrive and Google accounts through browser-based OAuth, with an independent configuration per account. Removing a profile never deletes online files. |
| FR-02 | Sync engine management     | Detect the installed engines and their versions, generate their configuration, run them and interpret their output. Missing engines come with clear install instructions. The application never runs privileged commands. |
| FR-03 | Local synchronization      | Bidirectional, download-only and upload-only modes; manual and automatic runs; selective sync; configurable local and remote folders and interval; start, stop and pause. Folders managed by different profiles must not overlap. |
| FR-04 | Background synchronization | OneDrive uses the engine's monitor mode. Google Drive uses a scheduler with debouncing, no overlapping runs, retries with exponential backoff and suspension on dangerous conditions. Periodic sync is not presented as real-time. |
| FR-05 | Unified dashboard          | One view of all accounts: status, folders, storage, last and next sync, transfers, errors and warnings, plus global controls. |
| FR-06 | Transfer monitoring        | Live logs, progress, upload/download/delete history, failed operations and per-account filters, stored in SQLite. Exported logs contain no credentials. |
| FR-07 | Data protection            | Dry-run previews, safe initial sync, detection of missing mounts and unexpectedly empty folders, deletion thresholds, duplicate-process prevention and confirmation for destructive operations. Sync is not a backup. |
| FR-08 | Conflict handling          | Detect conflicts, keep both versions when possible, let the user choose a version and set default policies per account. |
| FR-09 | Google Drive specifics     | Native Docs, Sheets and Slides, export formats, duplicate names, shortcuts, API quotas and an optional custom OAuth client ID. |
| FR-10 | OneDrive specifics         | Personal and Business accounts, unsupported files, Personal Vault, OneNote and Microsoft Graph limits. |
| FR-11 | Desktop integration        | Application menu entry, icon, system tray, notifications, autostart and opening folders in the file manager. |
| FR-12 | Settings                   | Light, dark and system themes; English and Romanian; notifications; autostart; close behaviour; intervals; transfer limits; log level. |

## Non-functional requirements

- Everyday operations run without root privileges.
- The interface stays responsive while synchronizing.
- Multiple accounts run at the same time, with isolated configuration.
- Tokens and passwords are never committed, logged or stored with loose
  permissions.
- External commands run with separate arguments, never through a shell string.
- Configuration is validated before it is saved.
- Interrupted synchronizations can be recovered, within the engines' limits.
- Destructive scenarios are tested on synthetic data and simulated engines first.
- Errors are explained in plain language.
- The code follows SOLID principles and is easy to extend with new providers.

## Safety rules

1. `rclone bisync --resync` and `--force` never run automatically without a
   validated policy and explicit user approval.
2. A missing or unexpectedly empty local folder stops synchronization instead
   of propagating deletions.
3. Disconnecting an account or uninstalling the application never deletes
   online files.
4. End-to-end tests use dedicated test accounts and folders only.
