"""Guides the user through adding a cloud account (FR-01)."""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import (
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
    AccountProfile,
    CloudAccount,
    ProviderType,
    SyncDirection,
    SyncTarget,
    new_account_id,
)
from cloudsync_gui.domain.models.profile import MAX_DISPLAY_NAME_LENGTH
from cloudsync_gui.presentation.labels import provider_label

DEFAULT_FOLDER_NAMES = {
    ProviderType.ONEDRIVE: "OneDrive",
    ProviderType.GOOGLE_DRIVE: "GoogleDrive",
}
"""The default local folders proposed in the project specification."""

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

    def tr(text: str) -> str:
        return QCoreApplication.translate("AccountWizard", text)

    return {
        SyncDirection.BIDIRECTIONAL: tr("Two-way: keep both sides the same"),
        SyncDirection.DOWNLOAD_ONLY: tr("Download only: never change online files"),
        SyncDirection.UPLOAD_ONLY: tr("Upload only: never delete online files"),
    }


class DetailsPage(QWizardPage):
    """Name, local folder and direction of the new account."""

    def __init__(
        self,
        provider: ProviderType,
        existing: Sequence[AccountProfile],
        home: Path,
    ) -> None:
        super().__init__()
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
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error_label)

        self.name_edit.textChanged.connect(self.completeChanged)
        self.folder_edit.textChanged.connect(self.completeChanged)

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
        if self.folder in self._taken_folders:
            return self.tr("Another account already uses this folder.")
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


class SummaryPage(QWizardPage):
    """Shows what will be created before the user confirms."""

    def __init__(self, details: DetailsPage) -> None:
        super().__init__()
        self._details = details
        self.setTitle(self.tr("Summary"))
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(self.summary_label)

    def initializePage(self) -> None:  # noqa: N802 - Qt method name
        details = self._details
        self.summary_label.setText(
            self.tr(
                "<b>{name}</b><br>Folder: {folder}<br>{direction}<br><br>"
                "Nothing is synchronized yet. Signing in to the account is the "
                "next step."
            ).format(
                name=details.name_edit.text().strip(),
                folder=details.folder,
                direction=direction_labels()[details.direction],
            )
        )


class AccountWizard(QWizard):
    """Collects the details of a new account and builds its profile.

    The wizard only describes the account. It creates no folder, starts no
    synchronization and contacts no service; saving and signing in are done
    by whoever opened it.
    """

    def __init__(
        self,
        provider: ProviderType,
        existing: Sequence[AccountProfile] = (),
        *,
        home: Path | None = None,
        clock: Clock = lambda: datetime.now(UTC),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("accountWizard")
        self.setWindowTitle(
            self.tr("Add {provider} Account").format(provider=provider_label(provider))
        )
        self._provider = provider
        self._clock = clock
        self.details_page = DetailsPage(provider, existing, home or Path.home())
        self.summary_page = SummaryPage(self.details_page)
        self.addPage(self.details_page)
        self.addPage(self.summary_page)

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
                ),
            )
            return AccountProfile(account=account, created_at=self._clock())
        except DomainError:
            return None
