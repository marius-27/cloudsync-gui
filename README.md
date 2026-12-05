# CloudSync GUI

CloudSync GUI is a Linux desktop application for managing and synchronizing
Microsoft OneDrive and Google Drive accounts. It uses the
[OneDrive Client for Linux](https://github.com/abraunegg/onedrive) and
[rclone](https://rclone.org/) as separate synchronization engines. This
repository is currently in development; the examples below use version
`0.3.0.dev0` and a local checkout.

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
chmod +x dist/CloudSync_GUI-0.3.0.dev0-x86_64.AppImage
./dist/CloudSync_GUI-0.3.0.dev0-x86_64.AppImage
```

The build downloads the pinned AppImage tools on first use and verifies their
checksums. The resulting file contains Python and the application's runtime
libraries. The synchronization engines must still be installed on the host and
available on `PATH`. If the system cannot mount an AppImage using FUSE, try:

```sh
APPIMAGE_EXTRACT_AND_RUN=1 ./dist/CloudSync_GUI-0.3.0.dev0-x86_64.AppImage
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
sudo pacman -U cloudsync-gui-0.3.0.dev0-1-any.pkg.tar.zst
cloudsync-gui
```

The archive is local and its checksum is not verified by the development
recipe. See [the Arch package instructions](packaging/arch/README.md) for
dependency checks, package tests and removal. The package and its dependencies were tested in an isolated CachyOS root;
post-install hooks, a full clean Arch installation and a graphical desktop
session still need verification.

## Python environment

Python **3.14 or newer** and uv are required. The following builds a wheel and
installs it with its dependencies in a separate environment, without installing
into the system Python:

```sh
uv build --wheel --out-dir dist
uv venv --python 3.14 "$HOME/.local/share/cloudsync-gui-python"
uv pip install --python "$HOME/.local/share/cloudsync-gui-python/bin/python" \
  dist/cloudsync_gui-0.3.0.dev0-py3-none-any.whl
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
