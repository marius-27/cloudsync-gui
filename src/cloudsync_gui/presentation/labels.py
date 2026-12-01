"""User-facing names for domain values."""

from html import escape
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLocale

from cloudsync_gui.domain.models import (
    AccountStorage,
    CloudAccount,
    CompatibilityProblem,
    CompatibilityReport,
    FolderIssue,
    PreviewAction,
    ProviderType,
    SyncDirection,
    SyncPreview,
    SyncState,
    SyncStatus,
    TransferProgress,
    TransferSummary,
    has_continuous_mode,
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


MAX_COMPATIBILITY_EXAMPLES = 20
"""Items listed per kind of problem; the rest are only counted."""


def compatibility_summary(report: CompatibilityReport) -> str:
    """What a compatibility check found (D31), as rich text for a dialog."""
    if report.is_clean:
        return QCoreApplication.translate(
            _CONTEXT, "No problems found among {count} checked item(s)."
        ).format(count=report.checked_items)
    headings = {
        CompatibilityProblem.UNEXPORTABLE_DOCUMENT: QCoreApplication.translate(
            _CONTEXT,
            "{count} Google document(s) cannot be exported in the chosen formats "
            "and are <b>not synchronized</b>:",
        ),
        CompatibilityProblem.DUPLICATE_NAME: QCoreApplication.translate(
            _CONTEXT,
            "{count} name(s) are used by several items in Google Drive; "
            "<b>only one of each is synchronized</b>:",
        ),
        CompatibilityProblem.INVALID_NAME: QCoreApplication.translate(
            _CONTEXT,
            "{count} name(s) are not accepted by OneDrive; these items "
            "<b>stay on this computer only</b>:",
        ),
        CompatibilityProblem.PATH_TOO_LONG: QCoreApplication.translate(
            _CONTEXT,
            "{count} path(s) are too long for OneDrive; these items "
            "<b>stay on this computer only</b>:",
        ),
        CompatibilityProblem.CASE_CONFLICT: QCoreApplication.translate(
            _CONTEXT,
            "{count} name(s) differ from another only in letter case, which "
            "OneDrive treats as the same; <b>only one of each is uploaded</b>:",
        ),
    }
    parts: list[str] = []
    for problem, heading in headings.items():
        issues = report.with_problem(problem)
        if not issues:
            continue
        items = "".join(
            f"<li><code>{escape(str(issue.path))}</code>"
            + (f" ({escape(issue.detail)})" if issue.detail else "")
            + "</li>"
            for issue in issues[:MAX_COMPATIBILITY_EXAMPLES]
        )
        hidden = len(issues) - MAX_COMPATIBILITY_EXAMPLES
        if hidden > 0:
            more = QCoreApplication.translate(_CONTEXT, "and {count} more")
            items += f"<li>{more.format(count=hidden)}</li>"
        parts.append(f"<p>{heading.format(count=len(issues))}</p><ul>{items}</ul>")
    return "".join(parts)


def compatibility_scope(provider: ProviderType) -> str:
    """What a compatibility check of this service covers, and what it cannot."""
    texts = {
        ProviderType.GOOGLE_DRIVE: QCoreApplication.translate(
            _CONTEXT,
            "Every item in the chosen Google Drive folders was listed; nothing "
            "was changed.",
        ),
        ProviderType.ONEDRIVE: QCoreApplication.translate(
            _CONTEXT,
            "Every item in the chosen folders on this computer was checked; "
            "nothing was changed. Online items OneDrive cannot download, such "
            "as OneNote notebooks and the Personal Vault, cannot be listed in "
            "advance: they are reported during synchronization, when the "
            "OneDrive client mentions them.",
        ),
    }
    return texts[provider]


def mode_label(account: CloudAccount) -> str:
    """How the account synchronizes, in a few words, for its card."""

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    target = account.sync_target
    direction = {
        SyncDirection.BIDIRECTIONAL: tr("Two-way"),
        SyncDirection.DOWNLOAD_ONLY: tr("Download only"),
        SyncDirection.UPLOAD_ONLY: tr("Upload only"),
    }[target.direction]
    minutes = max(1, round(target.interval_seconds / 60))
    if has_continuous_mode(account.provider):
        schedule = tr("continuous; checks online every {minutes} min").format(
            minutes=minutes
        )
    else:
        schedule = tr("every {minutes} min and after local changes").format(
            minutes=minutes
        )
    return f"{direction} · {schedule}"


def attention_label(status: SyncStatus) -> str | None:
    """The button that fixes what stopped the account, if anything can."""

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    if status.sign_in_required:
        return tr("Sign In…")
    if status.reconciliation_required:
        return tr("Review First Synchronization…")
    if status.deletion_limit_exceeded:
        return tr("Review Deletions…")
    return None


def data_size(size: int) -> str:
    """``size`` bytes as people read it (e.g. 5.38 KiB), in the user's locale."""
    return QLocale().formattedDataSize(size)


def transfers_label(summary: TransferSummary) -> str:
    """What the last run did, in one line, for an account's card."""

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    if summary.is_empty:
        return tr("Last run: nothing to change")
    parts = [
        text.format(count=count)
        for count, text in (
            (summary.uploaded, tr("{count} uploaded")),
            (summary.downloaded, tr("{count} downloaded")),
            (summary.deleted_locally, tr("{count} deleted here")),
            (summary.deleted_online, tr("{count} deleted online")),
        )
        if count
    ]
    if summary.bytes_transferred:
        parts.append(data_size(summary.bytes_transferred))
    return tr("Last run: {parts}").format(parts=" · ".join(parts))


def duration(seconds: int) -> str:
    """A rough time left: ``45 s``, ``3 min``, ``2 h 5 min``."""

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    if seconds < 60:
        return tr("{n} s").format(n=seconds)
    minutes = round(seconds / 60)
    if minutes < 60:
        return tr("{n} min").format(n=minutes)
    hours, minutes = divmod(minutes, 60)
    return tr("{h} h {m} min").format(h=hours, m=minutes)


def progress_label(progress: TransferProgress) -> str:
    """How far a running transfer is, with whatever the engine reported."""

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    parts: list[str] = []
    if progress.bytes_total and progress.bytes_done is not None:
        parts.append(
            tr("{done} of {total}").format(
                done=data_size(progress.bytes_done),
                total=data_size(progress.bytes_total),
            )
        )
        if progress.bytes_per_second:
            parts.append(
                tr("{rate}/s").format(rate=data_size(progress.bytes_per_second))
            )
        if progress.seconds_left is not None:
            parts.append(
                tr("about {time} left").format(time=duration(progress.seconds_left))
            )
    elif progress.files_total and progress.files_done is not None:
        parts.append(
            tr("{done} of {total} file(s)").format(
                done=progress.files_done, total=progress.files_total
            )
        )
    elif progress.files_done:
        parts.append(tr("{n} item(s) done so far").format(n=progress.files_done))
    return " · ".join(parts) or tr("Working…")


def local_storage_label(storage: AccountStorage) -> str | None:
    """The local folder's size and the disk's free space, for the card."""

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    if storage.local is not None:
        local = storage.local
        text = tr("On this computer: {used} in {files} file(s) · {free} free on disk")
        return text.format(
            used=data_size(local.used), files=local.files, free=data_size(local.free)
        )
    if storage.local_error is not None:
        return tr("On this computer: cannot be measured ({error})").format(
            error=storage.local_error
        )
    return None


def cloud_storage_label(storage: AccountStorage) -> str | None:
    """What the service says about the account's space, for the card."""

    def tr(text: str) -> str:
        return QCoreApplication.translate(_CONTEXT, text)

    result = storage.cloud
    if result is None:
        return None
    if result.usage is None:
        return tr("Online: {reason}").format(reason=result.error or tr("not reported"))
    usage = result.usage
    parts: list[str] = []
    if usage.used is not None and usage.total is not None:
        parts.append(
            tr("{used} of {total} used").format(
                used=data_size(usage.used), total=data_size(usage.total)
            )
        )
    elif usage.used is not None:
        parts.append(tr("{used} used").format(used=data_size(usage.used)))
    if usage.free is not None:
        parts.append(tr("{free} free").format(free=data_size(usage.free)))
    if not parts:
        return tr("Online: not reported")
    return tr("Online: {parts}").format(parts=" · ".join(parts))
