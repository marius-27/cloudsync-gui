# Supported desktop environments

CloudSync GUI is a Qt 6 application (PySide6) for Linux. It uses
freedesktop.org standards for its desktop integration rather than code for a
specific desktop, so it is expected to run under most Linux desktops. Only the
configurations listed as tested below have actually been checked.

## Tested

| Environment | Session | Result |
| --- | --- | --- |
| KDE Plasma on CachyOS (Arch-based) | Wayland | Development and release testing: main window, account wizard, sign-in in the browser, OneDrive and Google Drive synchronization, account removal |
| Clean Arch Linux (container), shown on the KDE Plasma Wayland session above | Wayland | Package installation with pacman, start of the installed application, main window and the add-account dialog checked visually |

The automated test suite runs the interface with Qt's `offscreen` platform; it
checks widgets and behavior, not the look under a particular desktop.

The tray icon, desktop notifications and starting at login are implemented and
covered by automated tests, and the autostart entry is checked with
`desktop-file-validate`, but they have not been checked by hand in a desktop
session for this release.

## Expected to work, not tested

GNOME, Xfce, Cinnamon, MATE, LXQt and other desktops, on Wayland or X11. Qt
selects its Wayland or X11 platform automatically.

## Integration features and requirements

| Feature | Mechanism | Notes |
| --- | --- | --- |
| Tray icon and menu | Qt system tray (StatusNotifierItem where available) | Supported by KDE Plasma and most desktops. Stock GNOME has no tray: install the *AppIndicator and KStatusNotifierItem Support* extension. Without a tray, closing the window quits the application. |
| Notifications | Shown through the tray icon | Without a tray, synchronization problems are still shown on the account cards and in **Activity**. |
| Start at login | XDG autostart entry in `~/.config/autostart/` | Desktops that follow the XDG autostart specification run it at login. |
| Applications menu | Desktop entry and SVG icon; the packages install them system-wide, **File → Add to Applications Menu** creates a user-level entry | Needs Qt SVG support for the icon (included in the AppImage, a dependency of the Arch package). |
| Sign-in | The system's default web browser | OneDrive sign-in also requires copying the final address back into the dialog. |
| Credential encryption | Secret Service keyring (for example GNOME Keyring or KWallet's Secret Service support) | Without a usable keyring, Google Drive sign-in data is stored unencrypted in an owner-only file; see [limitations](limitations.md). |
| Network changes | Qt network information (NetworkManager, or GLib's network monitor) | Used to retry after the connection returns; synchronization still works without it. |

When the application runs from a source checkout without an installed desktop
entry, Qt can log that the desktop portal could not register the application
ID. This message is harmless.

## Not supported

- Flatpak; see the [compatibility investigation](flatpak-compatibility.md).
- Operating systems other than Linux.
- AppImage builds for architectures other than x86-64.
