# CloudSync GUI user guide

This guide describes CloudSync GUI 1.0.0. Menu names below are in English;
Romanian is also available in the application. Installation is described in
the project's [README](../README.md). Read the
[security and synchronization limitations](limitations.md) before relying on
the application for important data.

## Before adding an account

CloudSync GUI manages separate synchronization programs. Install the
[OneDrive Client for Linux](https://github.com/abraunegg/onedrive) version 2.5.0
or newer for OneDrive, and [rclone](https://rclone.org/) version 1.66.0 or newer
with its Google Drive backend and required bisync options for Google Drive.
The application reports when a required engine is missing or unsupported.

Choose a separate local folder for each account. Do not select overlapping
folders for accounts that will synchronize at the same time. Check that the
correct disk is mounted and that you have a separate backup of important data
before the first synchronization. Synchronization can propagate changes and,
in two-way mode, deletions between the computer and the cloud.

## Add and sign in to an account

1. Open CloudSync GUI and choose **File → Add Account…**. Select OneDrive or
   Google Drive.
2. Enter a recognizable name and choose the local folder. Choose a direction and
   how often the cloud is checked. The optional startup checkbox makes this
   account start synchronizing when the application starts; it does not itself
   arrange for the application to start at login.
3. For Google Drive, choose the shared rclone OAuth client or provide your own
   client ID and secret; your own client is recommended (see below). Review the
   summary and finish the wizard. Saving an account and signing in are separate
   from starting synchronization.
4. Follow the sign-in dialog. For OneDrive, open the sign-in link, complete the
   browser steps, then paste the full redirected address into the dialog and
   choose **Finish Sign-in**. For Google Drive, approve access in the browser;
   the dialog continues when authorization completes. Enter your password on
   the service's own page, not into CloudSync GUI. If your browser is signed in
   to several accounts, check that you choose the account you are adding: the
   application synchronizes whichever account you approve.

### Your own Google OAuth client

rclone's shared Google Drive client is heavily rate-limited, which makes
transfers of many files slow, and rclone reports that it is being retired
during 2026. A free client of your own avoids both problems:

1. In the [Google Cloud Console](https://console.cloud.google.com/), create a
   project and enable the **Google Drive API** for it.
2. Configure the OAuth consent screen (Google Auth Platform) with the audience
   **External**, then publish the app to production. While it remains in
   testing, Google expires its sign-ins after seven days.
3. Create an OAuth client of the application type **Desktop app** and keep its
   client ID and secret private.
4. Enter them in the wizard under **Use my own Google OAuth client**. Google
   warns that the app is unverified because it is your own; continue to approve
   access.

The client is chosen when an account is added. To switch an existing account,
remove it and add it again with your client.

If sign-in fails, read the dialog's error and try again. An account whose
credentials expire can be reconnected using **File → Sign In Again…**.

## Start, stop and inspect synchronization

The **Dashboard** shows an account card with its folder, status, warnings,
transfer information and storage figures when available. Use the card's
**Start** or **Stop** button, or the corresponding commands in **File**. Use
**File → Synchronize Now…** to request a run and the dashboard's global controls
to work with multiple accounts. The folder button opens the local folder in the
file manager.

The first two-way synchronization and some later changes may require a **Full
Comparison**. Read the dialog carefully: it describes the two sides, possible
changes and backup location. Review the preview when available and confirm only
when you understand the consequences. A failed preview is not proof that the
operation is safe. Cancel if the folder, mount or remote account is not what you
expected.

When a system tray is available, closing or minimizing the window can hide the
application while synchronization continues. Choose **File → Quit** or the
tray's **Quit** action to exit; when transfers are active, follow the prompt and
allow the application time to stop its engines.

## Change account options

The **File** menu provides actions for **Change Synchronization Direction…**,
**Change Synchronization Interval…**, **Choose Folders…** and **Change Deletion
Limit…**. If there are multiple accounts, select the intended account first.
Changing direction or selected folders can require a new full comparison; read
the confirmation before proceeding.

- **Two-way** synchronizes changes in both directions and may propagate
  deletions. A deletion limit can stop a run that exceeds its configured rule.
- **Download only** does not change online files. **Upload only** does not
  delete online files. These modes can still copy or replace files on the
  destination, subject to the provider's behavior and the application's
  safeguards; they are not substitutes for independent backups.
- **Choose Folders…** restricts which folders are synchronized. The services
  implement selection differently, and changing the selection can require
  additional comparison or transfers.

Deletion limits are provider-specific, not a general guarantee against every
unwanted deletion. For example, the OneDrive client applies its large-deletion
check to a deleted folder and its direct children; files deleted individually
are not all combined into one global count. At the limit the client can stop
when the counted number is equal to the threshold, including the folder itself.
Google Drive's two-way limit is a percentage. If a limit stops a run, inspect
both sides before accepting a one-run override; cancel if unsure.

For Google Drive, **File → Google Document Formats…** changes export formats.
Google-native documents, duplicate names and some other items have limitations.
Use **File → Check Compatibility…** and **Help → Cloud Service Limitations…**
to review available checks and warnings; a check does not guarantee that it
finds every incompatible item.

## Conflicts, activity and settings

If the application reports conflicts, open **File → Conflicts…**, inspect the
versions and choose how to resolve them. **Compare Versions…** (or a
double-click on a conflict) shows this computer's version next to the online
one in the compare window described under *Compare files*; when only one
version's location is known, that version alone is shown.
**File → Conflict Policy…** controls how supported conflicts are handled. Read
the dialog for the affected account and backup location before making a
choice.

The **Activity** page shows recent recorded events, with a service filter and
**Refresh**. **File → Export Logs…** writes an export intended to omit known
credentials; review it for sensitive information before sharing it.

Open **Settings → Application Settings…** for theme, language and notification
preferences. A language change takes effect after restarting the application.
**Run only one copy of CloudSync GUI**, on by default, makes opening the
application again show the window already open instead of starting a second
copy. On Wayland the desktop may only highlight that window in the panel
rather than bring it to the front.
**View → Start at Login** controls application autostart, and **View → Theme**
provides quick theme choices. **File → Add to Applications Menu** creates a
user-level launcher when needed.

## Credentials, backups and removing an account

For Google Drive, when a supported system keyring is available, the app uses a
per-account password stored there to encrypt the rclone configuration. If no
usable keyring is found, the application warns that sign-in data is stored
unencrypted in a file restricted to the user. The OneDrive client stores its
own token in its account configuration. Protect your user account and do not
share configuration files or sign-in responses.

The app keeps configuration backups under `$XDG_STATE_HOME/cloudsync-gui/`
(`~/.local/state/cloudsync-gui/` by default). Google Drive file backups use
`$XDG_DATA_HOME/cloudsync-gui/backups/` (`~/.local/share/cloudsync-gui/backups/`
by default); dialogs show relevant locations. These safeguards do not replace
an independent backup, and different providers handle recovery differently.

To remove an account, choose **File → Remove Account…**, select the account and
read the confirmation. The account's local sign-in and settings are removed;
the synchronized local folder and online files remain. The dialog offers access
revocation where supported or directs you to the service's account page where
it cannot revoke access itself. Removing an account does not automatically
remove its previously kept file backups.

### See, restore and remove kept files

**File → Backups…** lists, account by account, the files the application kept
aside: local files a synchronization replaced or deleted, and versions left
out of a conflict decision. Each row shows the file's place in the folder,
when it was kept, its size and when it was last changed. The list is read in
the background; **Refresh** reads it again.

- **Compare…** (or a double-click) shows the kept copy next to the file now
  in its place, or only the copy's content when that place is empty. See
  *Compare files* below.
- **Open Folder** shows the folder holding the selected file in the file
  manager.
- **Restore…** puts the selected file back in its place, after confirmation.
  A file already there is first kept as a new backup, so nothing is lost. The
  restored file counts as a change on this computer: a two-way or upload-only
  account sends it online on the next run, while a download-only account
  replaces it again with the online version.
- **Move to Trash…** sends the selected files (several with Ctrl or Shift) to
  the desktop's trash, from where they can still be recovered until it is
  emptied. Nothing is deleted outright.
- **Online Version History…** explains where Google Drive or OneDrive keeps
  earlier versions of your files online and how to restore them there, and
  can open the service's website. The application cannot list those versions
  itself.

Restoring and moving to the trash are not available while the account is
synchronizing. For OneDrive accounts, the copies the client keeps next to the
file (`…-safeBackup-0001…`) are listed too, but only **Compare…** and
**Open Folder** work for them: decide about them in **File → Conflicts…** or
in the file manager, since they are synchronized like any other file.
**Compare…** shows such a copy next to the file it was made from.

### Compare files

The compare window only reads files; it never changes them. Files are read in
the background, so large ones do not block the application.

- **Text** (UTF-8, up to 5 MiB) is shown line by line. When two files are
  compared, they stand side by side: changed lines are yellow and marked `≠`,
  lines only in the kept copy are red and marked `-`, and lines only in the
  current file are green and marked `+`. The summary counts the differences;
  **Previous Difference** and **Next Difference** move between them. If only
  line endings differ, the summary says so.
- **Pictures** (PNG, JPEG, BMP, WebP and other formats Qt reads) are shown,
  next to each other when two are compared. SVG and XPM are shown as text.
- **Other files** (PDF, office documents, archives, larger text) are not
  shown. The window gives their kind and size and says whether the two files
  are identical, by comparing their content as a whole. **Open with Default
  Application** opens a file in the application your desktop uses for it.

Google Docs, Sheets and Slides are exported to local files and compared as
those files; their online version history stays on the Google Drive website.

## More information

- [Security and synchronization limitations](limitations.md)
- [Supported desktop environments](desktop-environments.md)
- [Installation and removal](../README.md)
