"""Guides the user through adding a cloud account (FR-01)."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
    QWizard,
    QWizardPage,
)

from cloudsync_gui.domain.errors import DomainError
from cloudsync_gui.domain.models import (
    DEFAULT_SYNC_INTERVAL,
    GOOGLE_CLIENT_ID_SUFFIX,
    AccountProfile,
    CloudAccount,
    FolderChecker,
    OAuthClient,
    ProviderType,
    SyncDirection,
    SyncTarget,
    new_account_id,
    paths_overlap,
)
from cloudsync_gui.domain.models.profile import MAX_DISPLAY_NAME_LENGTH
from cloudsync_gui.presentation.dialogs.interval_dialog import interval_spin_box
from cloudsync_gui.presentation.labels import folder_issue_message, provider_label

DEFAULT_FOLDER_NAMES = {
    ProviderType.ONEDRIVE: "OneDrive",
    ProviderType.GOOGLE_DRIVE: "GoogleDrive",
}
"""The default local folders proposed in the project specification."""

OWN_CLIENT_GUIDE = "https://rclone.org/drive/#making-your-own-client-id"
"""Step-by-step guide to creating a Google OAuth client for rclone."""

type Clock = Callable[[], datetime]


def unique_name(base: str, taken: set[str]) -> str:
    """``base``, or ``base 2``, ``base 3``… whichever is not taken yet."""
    lowered = {name.casefold() for name in taken}
    candidate, number = base, 2
    while candidate.casefold() in lowered:
        candidate, number = f"{base} {number}", number + 1
    return candidate


def suggest_folder(provider: ProviderType, home: Path, taken: set[Path]) -> Path:
    """``~/OneDrive``, or ``~/OneDrive 2``… if another account already uses it."""
    base = DEFAULT_FOLDER_NAMES[provider]
    names = {path.name for path in taken if path.parent == home}
    return home / unique_name(base, names)


def direction_labels() -> dict[SyncDirection, str]:
    """User-facing, translatable descriptions of each direction."""
    return {
        SyncDirection.BIDIRECTIONAL: QCoreApplication.translate(
            "AccountWizard", "Two-way: keep both sides the same"
        ),
        SyncDirection.DOWNLOAD_ONLY: QCoreApplication.translate(
            "AccountWizard", "Download only: never change online files"
        ),
        SyncDirection.UPLOAD_ONLY: QCoreApplication.translate(
            "AccountWizard", "Upload only: never delete online files"
        ),
    }


class DetailsPage(QWizardPage):
    """Name, local folder and direction of the new account."""

    def __init__(
        self,
        provider: ProviderType,
        existing: Sequence[AccountProfile],
        home: Path,
        protected: Sequence[Path] = (),
        check_folder: FolderChecker | None = None,
    ) -> None:
        super().__init__()
        self._protected = tuple(path.resolve() for path in protected)
        self._check_folder = check_folder
        self._others = [
            (profile.display_name, profile.account.sync_target.local_path)
            for profile in existing
        ]
        self.setTitle(self.tr("Account details"))
        self.setSubTitle(
            self.tr("Choose a name and the folder on this computer to synchronize.")
        )
        self._taken_names = {profile.display_name for profile in existing}
        self._taken_folders = {
            profile.account.sync_target.local_path for profile in existing
        }

        self.name_edit = QLineEdit(
            unique_name(provider_label(provider), self._taken_names)
        )
        self.name_edit.setMaxLength(MAX_DISPLAY_NAME_LENGTH)
        self.folder_edit = QLineEdit(
            str(suggest_folder(provider, home, self._taken_folders))
        )
        browse = QPushButton(self.tr("Browse…"))
        browse.clicked.connect(self._browse)
        self.direction_combo = QComboBox()
        for direction, label in direction_labels().items():
            self.direction_combo.addItem(label, direction.value)
        self.interval_spin = interval_spin_box(provider, DEFAULT_SYNC_INTERVAL)
        self.interval_spin.setToolTip(
            self.tr(
                "How often the cloud is checked for changes. Changes on this "
                "computer are sent as soon as they are noticed."
            )
        )
        self.error_label = QLabel()
        self.error_label.setObjectName("accountError")
        self.error_label.setWordWrap(True)

        folder_row = QHBoxLayout()
        folder_row.addWidget(self.folder_edit, stretch=1)
        folder_row.addWidget(browse)

        form = QFormLayout()
        form.addRow(self.tr("Name:"), self.name_edit)
        form.addRow(self.tr("Local folder:"), folder_row)
        form.addRow(self.tr("Synchronization:"), self.direction_combo)
        form.addRow(self.tr("Check the cloud every:"), self.interval_spin)
        self.start_automatically_check = QCheckBox(
            self.tr("Start synchronizing when CloudSync GUI starts")
        )
        self.start_automatically_check.setChecked(False)
        form.addRow("", self.start_automatically_check)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error_label)

        self.name_edit.textChanged.connect(self.completeChanged)
        self.folder_edit.textChanged.connect(self.completeChanged)
        # Upload-only needs no right to write in the folder.
        self.direction_combo.currentIndexChanged.connect(self.completeChanged)

    @property
    def direction(self) -> SyncDirection:
        # Qt hands item data back as a plain str, so convert it explicitly.
        return SyncDirection(str(self.direction_combo.currentData()))

    @property
    def folder(self) -> Path:
        return Path(self.folder_edit.text().strip()).expanduser()

    def problem(self) -> str | None:
        """Why the details cannot be accepted yet, or None if they can."""
        name = self.name_edit.text().strip()
        if not name:
            return self.tr("Enter a name for the account.")
        if name.casefold() in {taken.casefold() for taken in self._taken_names}:
            return self.tr("Another account already has this name.")
        folder_text = self.folder_edit.text().strip()
        if not folder_text or not self.folder.is_absolute():
            return self.tr("Choose a full folder path, such as ~/OneDrive.")
        if self._check_folder is not None:
            problem = self._check_folder(self.folder, self.direction, self._others)
            if problem is None:
                return None
            return folder_issue_message(
                problem.issue, self.folder, problem.other_account
            )
        if self.folder in self._taken_folders:
            return self.tr("Another account already uses this folder.")
        if any(paths_overlap(self.folder.resolve(), p) for p in self._protected):
            return self.tr(
                "This folder holds, or is inside, settings and sign-in data "
                "(such as ~/.config) that must never be uploaded. Choose a "
                "folder of its own, such as ~/OneDrive."
            )
        if self.folder.exists() and not self.folder.is_dir():
            return self.tr("This path is a file, not a folder.")
        return None

    def isComplete(self) -> bool:  # noqa: N802 - Qt method name
        problem = self.problem()
        self.error_label.setText(problem or "")
        return problem is None

    def _browse(self) -> None:
        start = self.folder if self.folder.exists() else Path.home()
        chosen = QFileDialog.getExistingDirectory(
            self, self.tr("Choose the local folder"), str(start)
        )
        if chosen:
            self.folder_edit.setText(chosen)


class GoogleClientPage(QWizardPage):
    """Optional: the user's own Google OAuth client (FR-09)."""

    def __init__(self) -> None:
        super().__init__()
        self.setTitle(self.tr("Google access"))
        self.setSubTitle(self.tr("Choose which OAuth client signs in to Google Drive."))
        explanation = QLabel(
            self.tr(
                "By default rclone's shared client is used. It is rate limited "
                "and Google is retiring it, so your own free client is "
                'recommended. <a href="{guide}">How to create one</a> '
                '(application type "Desktop app").'
            ).format(guide=OWN_CLIENT_GUIDE)
        )
        explanation.setWordWrap(True)
        explanation.setOpenExternalLinks(True)

        self.use_own_client = QCheckBox(self.tr("Use my own Google OAuth client"))
        self.client_id_edit = QLineEdit()
        self.client_id_edit.setPlaceholderText(f"…{GOOGLE_CLIENT_ID_SUFFIX}")
        self.client_secret_edit = QLineEdit()
        # Not shown on screen, and never stored in the accounts file.
        self.client_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.error_label = QLabel()
        self.error_label.setObjectName("accountError")
        self.error_label.setWordWrap(True)

        form = QFormLayout()
        form.addRow(self.tr("Client ID:"), self.client_id_edit)
        form.addRow(self.tr("Client secret:"), self.client_secret_edit)
        layout = QVBoxLayout(self)
        layout.addWidget(explanation)
        layout.addWidget(self.use_own_client)
        layout.addLayout(form)
        layout.addWidget(self.error_label)

        self.use_own_client.toggled.connect(self._update_fields)
        for edit in (self.client_id_edit, self.client_secret_edit):
            edit.textChanged.connect(self.completeChanged)
        self._update_fields()

    def client(self) -> OAuthClient | None:
        """The entered client, or None when rclone's own is used or invalid."""
        if not self.use_own_client.isChecked():
            return None
        try:
            return OAuthClient(
                client_id=self.client_id_edit.text().strip(),
                client_secret=self.client_secret_edit.text().strip(),
            )
        except DomainError:
            return None

    def problem(self) -> str | None:
        if not self.use_own_client.isChecked():
            return None
        try:
            OAuthClient(
                client_id=self.client_id_edit.text().strip(),
                client_secret=self.client_secret_edit.text().strip(),
            )
        except DomainError as error:
            return str(error) + "."
        return None

    def isComplete(self) -> bool:  # noqa: N802 - Qt method name
        problem = self.problem()
        self.error_label.setText(problem or "")
        return problem is None

    def _update_fields(self) -> None:
        enabled = self.use_own_client.isChecked()
        self.client_id_edit.setEnabled(enabled)
        self.client_secret_edit.setEnabled(enabled)
        self.completeChanged.emit()


class SummaryPage(QWizardPage):
    """Shows what will be created before the user confirms."""

    def __init__(
        self, details: DetailsPage, google_client: GoogleClientPage | None = None
    ) -> None:
        super().__init__()
        self._details = details
        self._google_client = google_client
        self.setTitle(self.tr("Summary"))
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary_label)

    def initializePage(self) -> None:  # noqa: N802 - Qt method name
        details = self._details
        access = ""
        if self._google_client is not None:
            client = self._google_client.client()
            access = (
                self.tr("Google access: your own client {id}").format(
                    id=client.client_id
                )
                if client is not None
                else self.tr("Google access: rclone's shared client")
            ) + "<br>"
        folder = str(details.folder)
        if not details.folder.exists():
            folder = self.tr("{folder} (created when the account is added)").format(
                folder=folder
            )
        self.summary_label.setText(
            self.tr(
                "<b>{name}</b><br>Folder: {folder}<br>{direction}<br>{access}<br>"
                "Nothing is synchronized yet. Signing in to the account is the "
                "next step."
            ).format(
                name=details.name_edit.text().strip(),
                folder=folder,
                direction=direction_labels()[details.direction],
                access=access,
            )
        )


class AccountWizard(QWizard):
    """Collects the details of a new account and builds its profile.

    The wizard only describes the account. It creates no folder, starts no
    synchronization and contacts no service; saving (and creating a missing
    folder) and signing in are done by whoever opened it.
    """

    def __init__(
        self,
        provider: ProviderType,
        existing: Sequence[AccountProfile] = (),
        *,
        home: Path | None = None,
        protected_folders: Sequence[Path] = (),
        check_folder: FolderChecker | None = None,
        clock: Clock = lambda: datetime.now(UTC),
        parent: QWidget | None = None,
    ) -> None:
        """``protected_folders`` hold private data: the local folder may not
        be one of them, be inside one or contain one. ``check_folder``, when
        given, checks the folder fully instead (FR-03, FR-07)."""
        super().__init__(parent)
        self.setObjectName("accountWizard")
        self.setWindowTitle(
            self.tr("Add {provider} Account").format(provider=provider_label(provider))
        )
        self._provider = provider
        self._clock = clock
        self.details_page = DetailsPage(
            provider, existing, home or Path.home(), protected_folders, check_folder
        )
        self.google_client_page = (
            GoogleClientPage() if provider is ProviderType.GOOGLE_DRIVE else None
        )
        self.summary_page = SummaryPage(self.details_page, self.google_client_page)
        self.addPage(self.details_page)
        if self.google_client_page is not None:
            self.addPage(self.google_client_page)
        self.addPage(self.summary_page)

    def oauth_client(self) -> OAuthClient | None:
        """The user's own Google OAuth client, if one was entered.

        Kept apart from the profile on purpose: the profile is saved in the
        accounts file, the secret must not be.
        """
        if self.google_client_page is None:
            return None
        return self.google_client_page.client()

    def profile(self) -> AccountProfile | None:
        """The profile described by the wizard, or None if it is invalid."""
        details = self.details_page
        if details.problem() is not None:
            return None
        try:
            account = CloudAccount(
                id=new_account_id(self._provider),
                display_name=details.name_edit.text().strip(),
                provider=self._provider,
                sync_target=SyncTarget(
                    local_path=details.folder,
                    remote_path=PurePosixPath("/"),
                    direction=details.direction,
                    interval_seconds=details.interval_spin.value() * 60,
                ),
            )
            return AccountProfile(
                account=account,
                created_at=self._clock(),
                start_automatically=details.start_automatically_check.isChecked(),
            )
        except DomainError:
            return None
