# Flatpak compatibility investigation

Status: **not ready to distribute as Flatpak**. This is a source review and a
review of Flatpak's documentation, not a tested Flatpak build. Flatpak 1.18.6
is present on the development machine, but `flatpak-builder` and Flatpak
runtimes are not installed. No manifest or package was built for this review.

## Findings

- **Engines.** The app discovers `onedrive` and `rclone` on its `PATH`, runs
  them directly, and checks their versions (and rclone's capabilities). A
  Flatpak sandbox does not normally see the host's executables. Bundle both
  engines and their dependencies in `/app`, or redesign discovery and process
  management to run host commands. Flatpak supports bundling dependencies;
  [`flatpak-spawn --host`](https://docs.flatpak.org/en/latest/flatpak-command-reference.html#flatpak-spawn)
  runs commands on the host and requires a separate security and lifecycle
  assessment. Merely exposing `/usr` is not a solution: it is a reserved
  sandbox path. [Sandbox permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html),
  [dependencies](https://docs.flatpak.org/en/latest/dependencies.html).
- **Private folders and sync safety.** `infrastructure/locations.py` protects
  the XDG config, state, cache and data roots from synchronization. Flatpak
  changes these locations inside its sandbox. If access to the host home or
  other host folders is granted, the sandbox's XDG values alone do not
  establish that host credential directories are protected. Determine the
  host paths safely and test that no accessible host credentials, tokens or
  application state can be selected or included through a parent or symlink.
  Also test unavailable mounts and deletion protections from the sandbox's
  mount namespace before enabling synchronization. Broad home access alone is
  not a substitute for these checks.
- **Folder access.** Synchronization needs lasting read/write access to chosen
  directories, including removable or external mounts. Evaluate document
  portal grants versus explicit filesystem permissions and verify persistence
  across restarts, paths passed to engines, symlinks, and revoked permissions.
  Flatpak's [filesystem rules](https://docs.flatpak.org/en/latest/sandbox-permissions.html#filesystem-access)
  include reserved paths and exceptions even for `home` and `host`.
- **Processes.** Recovery currently scans `/proc` for engines belonging to an
  account and can stop a matching orphan. The sandbox cannot normally inspect
  host processes. If engines run on the host, orphan detection, per-account
  isolation, stopping, and shutdown must be redesigned and tested; launching
  a host command alone does not preserve those guarantees. Bundled engines
  avoid that host visibility mismatch, but recovery across sandbox restarts
  still requires testing.
- **Credentials and existing accounts.** The current keyring adapter uses the
  Secret Service directly, and encrypted rclone configuration relies on its
  stored password. Verify access, locking and failure behavior under the
  selected portal/permission model before offering it. The
  [Secret portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Secret.html)
  provides a per-application master secret; it is not a drop-in implementation
  of the current per-account keyring interface. XDG remapping also means a
  Flatpak does not automatically use existing native profiles; any migration
  must preserve credentials, backups and account isolation without copying
  secrets into a sync folder.
- **Desktop integration.** The existing autostart and manual registration code
  writes desktop files that launch `sys.executable`. A sandbox interpreter
  path cannot be assumed to be a host launch command, and sandbox XDG paths
  differ from the host's. Use and test the
  [Background portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.Background.html)
  for background/autostart, and Flatpak exports for the launcher. Check tray,
  notifications, browser authorization, file manager integration and Wayland
  window grouping in the target desktops. Exported desktop and icon names must
  match the application ID; `flatpak-builder` has rename options. See
  [manifest file renaming](https://docs.flatpak.org/en/latest/manifests.html#file-renaming).

## Proposed next experiment

Use a disposable Flatpak profile and a manifest that bundles both engines,
Python and the required Qt/runtime dependencies. Start with the narrowest
practical permissions and temporary local test directories; do not connect
real accounts or run against real synchronized data. First establish private
path protection and mount behavior, then exercise fake engines and recovery,
followed by credential, portal and desktop integration tests. Only after those
checks pass should real-provider tests or a distributable manifest be
considered. Runtime versions, engine updates and their licenses must be
maintained as part of the package.
