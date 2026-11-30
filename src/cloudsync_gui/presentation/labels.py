"""User-facing names for domain values."""

from html import escape
from pathlib import Path

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import (
    FolderIssue,
    PreviewAction,
    ProviderType,
    SyncPreview,
    SyncState,
    SyncStatus,
)

_CONTEXT = "labels"


def provider_label(provider: ProviderType) -> str:
    """The service's name as shown to the user."""
    names = {
        ProviderType.ONEDRIVE: "OneDrive",
        ProviderType.GOOGLE_DRIVE: "Google Drive",
    }
    return names[provider]


def provider_description(provider: ProviderType) -> str:
    """One line explaining what connecting this service involves."""
    texts = {
        ProviderType.ONEDRIVE: QCoreApplication.translate(
            _CONTEXT,
            "Personal and work Microsoft accounts. Uses the onedrive client.",
        ),
        ProviderType.GOOGLE_DRIVE: QCoreApplication.translate(
            _CONTEXT, "Google accounts. Uses rclone."
        ),
    }
    return texts[provider]


def state_label(state: SyncState) -> str:
    """A short, translatable description of a synchronization state."""
    texts = {
        SyncState.STOPPED: QCoreApplication.translate(_CONTEXT, "Stopped"),
        SyncState.STARTING: QCoreApplication.translate(_CONTEXT, "Starting…"),
        SyncState.IDLE: QCoreApplication.translate(_CONTEXT, "Up to date"),
        SyncState.SYNCING: QCoreApplication.translate(_CONTEXT, "Syncing…"),
        SyncState.STOPPING: QCoreApplication.translate(_CONTEXT, "Stopping…"),
        SyncState.ERROR: QCoreApplication.translate(_CONTEXT, "Error"),
    }
    return texts[state]


def status_message(account_name: str, status: SyncStatus) -> str:
    """One sentence about an account's synchronization, for the status bar.

    Times are shown in the computer's local time zone.
    """

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    last = (
        status.last_sync_at.astimezone().strftime("%H:%M")
        if status.last_sync_at is not None
        else None
    )
    if status.state is SyncState.ERROR:
        return tr("'{name}': {error}").format(
            name=account_name, error=status.error_message
        )
    if status.warning_message:
        return tr("'{name}': {warning}").format(
            name=account_name, warning=status.warning_message
        )
    if status.state is SyncState.STOPPED and last is not None:
        return tr("'{name}' was synchronized at {time}.").format(
            name=account_name, time=last
        )
    if status.state is SyncState.IDLE and last is not None:
        return tr("'{name}' is up to date (synchronized at {time}).").format(
            name=account_name, time=last
        )
    return tr("'{name}': {state}").format(
        name=account_name, state=state_label(status.state)
    )


def folder_issue_message(
    issue: FolderIssue,
    folder: Path,
    other_account: str | None = None,
    mount_point: Path | None = None,
) -> str:
    """Why ``folder`` cannot be synchronized, for the user."""
    texts = {
        FolderIssue.NOT_ABSOLUTE: QCoreApplication.translate(
            _CONTEXT, "Choose a full folder path, such as ~/OneDrive."
        ),
        FolderIssue.PRIVATE_DATA: QCoreApplication.translate(
            _CONTEXT,
            "{folder} holds, or is inside, settings, keys and sign-in data (such "
            "as ~/.config or ~/.ssh) that must never be uploaded. Choose a "
            "folder of its own, such as ~/OneDrive.",
        ),
        FolderIssue.HOME_FOLDER: QCoreApplication.translate(
            _CONTEXT,
            "The whole home folder cannot be synchronized. Choose a folder of "
            "its own, such as ~/OneDrive.",
        ),
        FolderIssue.SYSTEM_FOLDER: QCoreApplication.translate(
            _CONTEXT,
            "{folder} is one of the system's own folders. Choose a folder in "
            "your home folder or on a drive of your own.",
        ),
        FolderIssue.TEMPORARY_FOLDER: QCoreApplication.translate(
            _CONTEXT,
            "{folder} is emptied when the computer restarts, which would look "
            "like every file was deleted. Choose a lasting folder.",
        ),
        FolderIssue.SHARED_WITH_ACCOUNT: QCoreApplication.translate(
            _CONTEXT,
            "{folder} shares files with the folder of '{other}'. Two accounts "
            "must not synchronize the same files.",
        ),
        FolderIssue.DRIVE_NOT_MOUNTED: QCoreApplication.translate(
            _CONTEXT,
            "The drive holding {folder} is not mounted (it was at {mount}). "
            "Nothing was synchronized: connect or mount it, then try again.",
        ),
        FolderIssue.IS_A_FILE: QCoreApplication.translate(
            _CONTEXT, "{folder} is a file, not a folder."
        ),
        FolderIssue.MISSING: QCoreApplication.translate(
            _CONTEXT,
            "The folder {folder} does not exist: it was deleted or renamed, or "
            "its drive is not mounted. Nothing was synchronized.",
        ),
        FolderIssue.NOT_READABLE: QCoreApplication.translate(
            _CONTEXT, "You are not allowed to read {folder}."
        ),
        FolderIssue.NOT_WRITABLE: QCoreApplication.translate(
            _CONTEXT,
            "You are not allowed to write in {folder}, or to create it there.",
        ),
    }
    return texts[issue].format(
        folder=folder, other=other_account or "", mount=mount_point or ""
    )


def preview_summary(preview: SyncPreview) -> str:
    """What a dry run found, as rich text for a dialog."""
    if preview.is_empty:
        return QCoreApplication.translate(
            _CONTEXT, "Both sides already match: nothing would be copied."
        )
    names = {
        PreviewAction.UPLOAD: QCoreApplication.translate(
            _CONTEXT, "{count} file(s) uploaded"
        ),
        PreviewAction.DOWNLOAD: QCoreApplication.translate(
            _CONTEXT, "{count} file(s) downloaded"
        ),
        PreviewAction.REPLACE_LOCAL: QCoreApplication.translate(
            _CONTEXT, "{count} file(s) on this computer replaced (kept as a backup)"
        ),
        PreviewAction.DELETE_LOCAL: QCoreApplication.translate(
            _CONTEXT, "<b>{count} file(s) deleted on this computer</b>"
        ),
        PreviewAction.DELETE_ONLINE: QCoreApplication.translate(
            _CONTEXT, "<b>{count} file(s) deleted online</b>"
        ),
    }
    lines: list[str] = []
    for action, text in names.items():
        count = preview.count(action)
        if not count:
            continue
        examples = ", ".join(escape(path) for path in preview.examples.get(action, ()))
        more = "…" if count > len(preview.examples.get(action, ())) else ""
        lines.append(f"<li>{text.format(count=count)}: {examples}{more}</li>")
    heading = QCoreApplication.translate(_CONTEXT, "A dry run found that it would:")
    return f"<p>{heading}</p><ul>{''.join(lines)}</ul>"
