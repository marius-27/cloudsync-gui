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
