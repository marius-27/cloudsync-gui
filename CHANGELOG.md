# Changelog

All notable changes to CloudSync GUI are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [1.2.1] - 2026-12-25

### Fixed

- The source archive and the Arch package build again with uv_build 0.14,
  which Arch Linux now ships.

## [1.2.0] - 2026-12-25

### Added

- **See the files kept aside** in **File → Backups…**: local files a
  synchronization replaced or deleted and versions left out of a conflict
  decision, account by account, with when they were kept, size and last
  change. **Restore…** puts one back, keeping the file already there as a new
  backup; **Move to Trash…** sends files to the desktop's trash instead of
  deleting them. For OneDrive accounts, the client's own `safeBackup` copies
  are listed too.
- **Compare a kept file with the current one** from **File → Backups…**
  (**Compare…** or a double-click): text side by side with changed, removed
  and added lines colored and marked, and buttons to move between the
  differences; pictures next to each other; other files compared as a whole.
  The window only reads files and can open them with their default
  application.
- **Compare the two versions of a conflict** before deciding, from
  **File → Conflicts…** (**Compare Versions…** or a double-click).
- **Online Version History…** in **File → Backups…** explains where Google
  Drive or OneDrive keeps earlier versions online and opens the service's
  website.

## [1.1.0] - 2026-12-08

### Added

- **Run only one copy of CloudSync GUI** in **Settings → Application
  Settings…**, on by default: opening the application again shows the window
  already open (also from the tray) instead of starting a second copy.

### Fixed

- The card of a Google Drive account kept in sync no longer shows *Stopped*
  with a *Start* button that did nothing between two runs: it shows *Waiting
  for the next check* and a *Stop* button that works.
- After a restart, account cards show the last synchronization recorded in the
  activity history instead of *Last sync: never*.
- Right after signing in, account cards ask for the online space again
  instead of showing *This account is not signed in yet*.

## [1.0.0] - 2026-12-05

The first stable release: everyday OneDrive and Google Drive synchronization
from a graphical interface. Read the
[security and synchronization limitations](docs/limitations.md) before
relying on it for important data.

### Added

- **Accounts:** several OneDrive and Google Drive accounts, added through a
  wizard with browser sign-in; your own Google OAuth client as an option;
  separate engine configuration per account; renewal of expired sign-ins;
  account removal that keeps local and online files and can revoke Google
  access.
- **Credentials:** Secret Service keyring support, rclone configurations
  encrypted with a per-account keyring password, owner-only file permissions,
  Google client secrets kept off command lines and settings output, and
  credentials removed from logs.
- **OneDrive synchronization:** manual runs and continuous monitor mode in
  two-way, download-only and upload-only directions, with stop controls and
  protection against duplicate engine processes.
- **Google Drive synchronization:** download and upload operations and two-way
  synchronization with rclone bisync, including the initial reconciliation,
  per-account working state and recovery when bisync requires it.
- **Scheduling:** per-account check intervals, local change monitoring with
  debouncing, retries with backoff, no overlapping runs, and several accounts
  coordinated at once.
- **Safety:** validation of synchronization folders, including folders that
  hold sign-in data; detection of missing mounts and unexpectedly emptied
  folders; a first-run comparison with a preview; deletion limits;
  confirmation of destructive operations; settings and state backups.
- **Selective synchronization:** choosing local and online folders, applied
  through the OneDrive client's rules and rclone filters, with overlap checks.
- **Service-specific handling:** Google document export formats, warnings for
  unexportable documents and duplicate names, reports of unsupported OneDrive
  items and invalid names, a compatibility check, and a cloud service
  limitations dialog.
- **Conflicts:** detection from engine output, a resolution dialog that keeps
  both versions available, and a conflict policy per account.
- **Dashboard and history:** account cards with status, transfer statistics,
  progress and local and online storage usage; global controls; warnings; an
  **Activity** page backed by SQLite with a service filter; log export that
  omits known credentials.
- **Desktop integration:** tray icon with overall status, desktop
  notifications with preferences, minimize to tray, start at login, desktop
  entry and icon, and saved theme and language settings.
- **Localization:** English and Romanian interfaces.
- **Error recovery:** network loss detection and retry, handling of service
  rate limits and expired authorization, recovery after an engine is killed,
  detection of invalid synchronization state, and a safe shutdown that stops
  running engines.
- **Packaging:** a Python package with the `cloudsync-gui` and
  `cloudsync-gui-check-dependencies` commands, an x86-64 AppImage build, an
  Arch Linux PKGBUILD, desktop and AppStream metadata, and a Flatpak
  compatibility investigation. The project is licensed under
  GPL-3.0-or-later.
- **Quality and measurements:** a GitHub Actions workflow running linting,
  formatting, type checks, translation checks and the test suite;
  reproducible benchmark datasets, resource sampling, payload verification and
  [measured OneDrive and Google Drive results](benchmarks/results/comparison-2026-12-05.md).
- **Documentation:** a [user guide](docs/user-guide.md),
  [limitations](docs/limitations.md),
  [supported desktop environments](docs/desktop-environments.md), a complete
  README and screenshots.

### Fixed

- Unsafe account identifiers are rejected.
- Local changes made while a synchronization run is in progress are sent in a
  following run.
- Excluded OneDrive sub-folders are applied through the client's `skip_dir`
  rule.
- File manager launch failures are reported.
- Partial downloads left by a killed rclone transfer are set aside.
- The Arch package depends on Qt SVG support, needed for the application icon.
- The **Activity** page shows full times and account names.

### Known issues

- After a restart, account cards show *Last sync: never* until the next
  synchronization; the **Activity** page keeps the history.
- Right after signing in, a card can show *This account is not signed in yet*
  until the application is restarted.
- rclone's shared Google OAuth client, the default for Google Drive sign-in,
  is being retired during 2026; use your own client.

## [0.2.0] - 2026-11-25

### Added

- External process management with an asynchronous Qt runner, output capture
  and executable discovery.
- OneDrive Client for Linux and rclone detection, version and capability
  checks, configuration and command builders, provider adapters and storage
  information.

### Fixed

- The process handle is guarded after cleanup.

## [0.1.0] - 2026-11-25

### Added

- Project setup, core domain models, the cloud provider and synchronization
  state contracts, and application services.
- The initial PySide6 window with dashboard navigation, account cards, a
  provider selection dialog and light and dark themes.

[Unreleased]: https://github.com/marius-27/cloudsync-gui/compare/v1.2.1...HEAD
[1.2.1]: https://github.com/marius-27/cloudsync-gui/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/marius-27/cloudsync-gui/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/marius-27/cloudsync-gui/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/marius-27/cloudsync-gui/compare/v0.2.0...v1.0.0
[0.2.0]: https://github.com/marius-27/cloudsync-gui/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/marius-27/cloudsync-gui/releases/tag/v0.1.0
