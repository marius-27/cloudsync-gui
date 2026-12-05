# CloudSync GUI

CloudSync GUI is a free and open-source Linux desktop application for
synchronizing Microsoft OneDrive and Google Drive accounts from one window. It
does not implement its own synchronization engine: it configures, runs and
monitors two established ones, the
[OneDrive Client for Linux](https://github.com/abraunegg/onedrive) for OneDrive
and [rclone](https://rclone.org/) for Google Drive.

![Dashboard with a OneDrive and a Google Drive account](assets/screenshots/dashboard.png)

*Screenshots show the application's real interface with example accounts and
data; they can be regenerated with `scripts/render_screenshots.py`.*

## Features

- Several OneDrive and Google Drive accounts side by side, each with its own
  local folder, sign-in and settings; accounts can synchronize at the same
  time.
- Two-way, *Download only* and *Upload only* synchronization; a check
  interval; selective synchronization with **Choose Folders…**.
- Browser-based sign-in; Google Drive sign-in can use your own OAuth client.
- Safeguards: deletion limits, a first-run comparison before two-way
  synchronization, protection against emptied folders, missing mounts and
  folders holding sign-in data, and backups of the settings and of replaced
  Google Drive files.
- Conflict listing and resolution, with a conflict policy per account.
- A dashboard with status, progress and local and online storage, and an
  **Activity** history of synchronization events.
- Tray icon, desktop notifications and optional start at login.
- English and Romanian interface; system, light and dark themes.
- Google document export formats, a compatibility check and log export that
  omits known credentials.

![Activity history](assets/screenshots/activity.png)

## Documentation

- [User guide](docs/user-guide.md)
- [Security and synchronization limitations](docs/limitations.md) — read before
  relying on the application for important data
- [Supported desktop environments](docs/desktop-environments.md)
- [Benchmarks and measured results](benchmarks/README.md)
- [Changelog](CHANGELOG.md)

## Requirements

- A Linux desktop with a system tray for the tray features.
- The abraunegg OneDrive client **2.5.0 or newer** for OneDrive accounts.
- **rclone 1.66.0 or newer**, with the Google Drive backend and the required
  bisync options, for Google Drive accounts.
- A desktop Secret Service keyring is recommended for storing the rclone
  configuration password. The application warns when secure storage is not
  available.

Install the engine for each service you intend to use using your distribution's
package manager or the engine's official installation instructions. The
application and the optional engines are separate: neither the AppImage nor
the Arch package bundles them. Python installations and the Arch package also
provide `cloudsync-gui-check-dependencies`, which reports both engines. Its exit
status is nonzero if either is unavailable, even if you only need one.

## AppImage

On x86-64 Linux, build the AppImage from this checkout with
[uv](https://docs.astral.sh/uv/):

```sh
uv run python scripts/build_appimage.py
chmod +x dist/CloudSync_GUI-*-x86_64.AppImage
./dist/CloudSync_GUI-*-x86_64.AppImage
```

The build downloads the pinned AppImage tools on first use and verifies their
checksums. The resulting file contains Python and the application's runtime
libraries. The synchronization engines must still be installed on the host and
available on `PATH`. If the system cannot mount an AppImage using FUSE, try:

```sh
APPIMAGE_EXTRACT_AND_RUN=1 ./dist/CloudSync_GUI-*-x86_64.AppImage
```

To remove it, stop the application and delete the AppImage file. If you enabled
**Start at Login** or used **Register application**, disable autostart before
removal and remove any unwanted `cloudsync-gui-managed.desktop` entries from
`~/.config/autostart/` and `~/.local/share/applications/`. These entries can
otherwise point to a file that has been removed or moved.

## Arch Linux

The development PKGBUILD builds from a source archive made locally from the
checkout. It uses Arch's Python and Qt packages and registers the desktop
launcher:

```sh
uv build --sdist --out-dir packaging/arch
cd packaging/arch
makepkg -s
sudo pacman -U cloudsync-gui-*-any.pkg.tar.zst
cloudsync-gui
```

The archive is local and its checksum is not verified by the development
recipe. See [the Arch package instructions](packaging/arch/README.md) for
dependency checks, package tests and removal. The package was built and
installed with pacman, including its hooks, in a clean Arch Linux container,
and the installed application was started and checked on a KDE Plasma desktop.

## Python environment

Python **3.14 or newer** and uv are required. The following builds a wheel and
installs it with its dependencies in a separate environment, without installing
into the system Python:

```sh
uv build --wheel --out-dir dist
uv venv --python 3.14 "$HOME/.local/share/cloudsync-gui-python"
uv pip install --python "$HOME/.local/share/cloudsync-gui-python/bin/python" \
  dist/cloudsync_gui-*-py3-none-any.whl
"$HOME/.local/share/cloudsync-gui-python/bin/cloudsync-gui-check-dependencies"
"$HOME/.local/share/cloudsync-gui-python/bin/cloudsync-gui"
```

Use a new environment path if that directory already contains an environment
you want to keep. This method does not install a system desktop launcher. To
remove the application, stop it and run:

```sh
uv pip uninstall --python "$HOME/.local/share/cloudsync-gui-python/bin/python" cloudsync-gui
```

User-managed desktop and autostart entries, if created, remain and may need to
be removed as described above.

## User data and Flatpak

Removing the application does not intentionally delete accounts, settings,
credentials, backups or synchronized files. Keep these until you have decided
whether you need them; deleting a synchronized folder is separate from
uninstalling the program. Where available, the app uses the XDG configuration,
state, cache and data directories.

Flatpak is **not currently supported**. The
[compatibility investigation](docs/flatpak-compatibility.md) describes the
remaining sandbox and data-safety work.

## Development

Python 3.14 and [uv](https://docs.astral.sh/uv/) are required. From the
project root:

```sh
uv sync --locked
uv run cloudsync-gui
uv run pytest -q
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Some integration tests are opt-in because they build packages or write to the
real keyring; their skip messages name the environment variable that enables
them. Continuous integration runs the same checks on every push and pull
request.

## License

CloudSync GUI is licensed under the
[GNU General Public License v3.0 or later](LICENSE).
