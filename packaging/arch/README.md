# Arch Linux development package

This recipe builds from a source distribution made locally from this checkout.
It does not fetch the private repository. From the project root, run:

```sh
uv build --sdist --out-dir packaging/arch
cd packaging/arch
makepkg -s
```

`makepkg -s` asks pacman to install missing build and runtime dependencies.
The resulting package can be installed with `sudo pacman -U cloudsync-gui-*.pkg.tar.zst`.
The source checksum is skipped because the archive is generated locally; use a
fixed, verified checksum and a public source URL when preparing a release.
Update `pkgver` in the PKGBUILD when the project version changes. OneDrive and
rclone are optional: install the backend for each service you intend to use.

After installation, run `cloudsync-gui-check-dependencies` to report the
availability and compatibility of both backends. Its exit status is nonzero
if either backend is unavailable; only the backend for the service you use
is required.

To rebuild the package in a temporary directory and test its staged files and
application startup, from the project root run:

```sh
CLOUDSYNC_TEST_ARCH=1 uv run pytest tests/integration/test_arch_package.py
```

This test requires `makepkg`, `bsdtar`, `uv`, and the PKGBUILD's Python build
requirements. It uses `makepkg --nodeps` and the test environment's runtime
libraries; it does not install the package or verify dependency resolution in a
clean Arch system.

To remove the Arch package, first stop CloudSync GUI and its synchronization,
then run `sudo pacman -R cloudsync-gui`. Pacman removes the packaged program
and its desktop entry but leaves the user's accounts, credentials, settings,
backups and synchronized files in place. If enabled from the application, the
separate user-managed autostart and application entries also remain; disable
**Start at Login** before removing the package and remove any unwanted
`cloudsync-gui-managed.desktop` entries from `~/.config/autostart/` and
`~/.local/share/applications/` afterward. Keep user data and backups unless you
have decided to delete them yourself.
