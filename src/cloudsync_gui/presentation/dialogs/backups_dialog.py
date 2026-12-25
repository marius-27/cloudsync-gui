"""The files the application kept aside, account by account (D37).

A kept file can be put back in its place; the file there, if any, is kept
aside in its turn, so a restore never loses anything. Files no longer
wanted go to the desktop's trash, never straight to deletion. Neither is
offered while the account synchronizes: a run may be moving files into
its backup folder, and puts them back from there if it is interrupted.
"""

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.domain.models import AccountProfile, KeptBackup, SyncDirection
from cloudsync_gui.presentation.labels import data_size

ListBackups = Callable[[AccountProfile], list[KeptBackup]]
"""The files kept for an account, newest first; may raise OSError."""

OpenFolder = Callable[[Path], bool]
"""Show a folder in the file manager; False when that failed."""

RestoreBackup = Callable[[AccountProfile, KeptBackup], KeptBackup | None]
"""Put a kept file back; returns the file it replaced, now kept, if any.
May raise OSError."""

TrashBackups = Callable[[list[KeptBackup]], int]
"""Move kept files to the trash; returns how many. May raise OSError, with
a ``moved`` count when some were moved before the failure."""


def _open_in_file_manager(folder: Path) -> bool:
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))


def _moment(moment: datetime) -> str:
    return moment.astimezone().strftime("%Y-%m-%d %H:%M:%S")


class BackupsDialog(QDialog):
    """Lists the files kept for the account chosen at the top."""

    def __init__(
        self,
        accounts: list[AccountProfile],
        list_backups: ListBackups,
        parent: QWidget | None = None,
        *,
        backup_root: Path | None = None,
        open_folder: OpenFolder = _open_in_file_manager,
        restore: RestoreBackup | None = None,
        trash: TrashBackups | None = None,
        is_running: Callable[[AccountProfile], bool] = lambda _: False,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(self.tr("Backups"))
        self.setMinimumSize(720, 420)
        self._accounts = list(accounts)
        self._list_backups = list_backups
        self._open_folder = open_folder
        self._restore = restore
        self._trash = trash
        self._is_running = is_running
        self._backups: list[KeptBackup] = []

        explanation = QLabel(
            self.tr(
                "Files the application moved aside instead of overwriting or "
                "deleting them: local files a synchronization replaced or "
                "deleted, and versions left out of a conflict decision. They "
                "are kept "
                "until you remove them{folder}."
            ).format(folder=f" ({backup_root})" if backup_root else "")
        )
        explanation.setWordWrap(True)

        self.account_choice = QComboBox()
        for profile in self._accounts:
            self.account_choice.addItem(profile.display_name)
        self.account_choice.currentIndexChanged.connect(self.refresh)
        account_row = QHBoxLayout()
        account_row.addWidget(QLabel(self.tr("Account:")))
        account_row.addWidget(self.account_choice, stretch=1)

        self.backup_list = QTreeWidget()
        self.backup_list.setRootIsDecorated(False)
        self.backup_list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.backup_list.setHeaderLabels(
            [
                self.tr("File"),
                self.tr("Kept"),
                self.tr("Size"),
                self.tr("Last changed"),
            ]
        )
        self.backup_list.itemSelectionChanged.connect(self._update_buttons)
        self.backup_list.itemDoubleClicked.connect(self.open_selected_folder)

        self.message = QLabel()
        self.message.setWordWrap(True)

        self.open_folder_button = QPushButton(self.tr("Open Folder"))
        self.open_folder_button.setAutoDefault(False)
        self.open_folder_button.clicked.connect(self.open_selected_folder)
        self.restore_button = QPushButton(self.tr("Restore…"))
        self.restore_button.setAutoDefault(False)
        self.restore_button.setVisible(restore is not None)
        self.restore_button.clicked.connect(self.restore_selected)
        self.trash_button = QPushButton(self.tr("Move to Trash…"))
        self.trash_button.setAutoDefault(False)
        self.trash_button.setVisible(trash is not None)
        self.trash_button.clicked.connect(self.trash_selected)
        self.refresh_button = QPushButton(self.tr("Refresh"))
        self.refresh_button.setAutoDefault(False)
        self.refresh_button.clicked.connect(self.refresh)
        action_row = QHBoxLayout()
        action_row.addWidget(self.refresh_button)
        action_row.addWidget(self.trash_button)
        action_row.addStretch()
        action_row.addWidget(self.open_folder_button)
        action_row.addWidget(self.restore_button)

        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(explanation)
        layout.addLayout(account_row)
        layout.addWidget(self.backup_list, stretch=1)
        layout.addWidget(self.message)
        layout.addLayout(action_row)
        layout.addWidget(close)
        self.refresh()

    def current_account(self) -> AccountProfile | None:
        index = self.account_choice.currentIndex()
        return self._accounts[index] if 0 <= index < len(self._accounts) else None

    def selected_backups(self) -> list[KeptBackup]:
        """The selected files, in the list's order."""
        indexes = sorted(
            self.backup_list.indexOfTopLevelItem(item)
            for item in self.backup_list.selectedItems()
        )
        return [self._backups[i] for i in indexes if 0 <= i < len(self._backups)]

    def selected(self) -> KeptBackup | None:
        """The selected file, when exactly one is selected."""
        chosen = self.selected_backups()
        return chosen[0] if len(chosen) == 1 else None

    def refresh(self) -> None:
        """Read the chosen account's backups again."""
        self._backups = []
        self.backup_list.clear()
        profile = self.current_account()
        if profile is None:
            self.message.setText(self.tr("There are no accounts."))
            self._update_buttons()
            return
        try:
            self._backups = list(self._list_backups(profile))
        except OSError as error:
            self.message.setText(
                self.tr("The backups could not be read: {error}").format(
                    error=error.strerror or error
                )
            )
            self._update_buttons()
            return
        not_known = self.tr("not known")
        for backup in self._backups:
            item = QTreeWidgetItem(
                self.backup_list,
                [
                    str(backup.path),
                    _moment(backup.taken_at) if backup.taken_at else not_known,
                    data_size(backup.size),
                    _moment(backup.modified_at),
                ],
            )
            item.setToolTip(0, str(backup.file))
        for column in range(self.backup_list.columnCount()):
            self.backup_list.resizeColumnToContents(column)
        first = self.backup_list.topLevelItem(0)
        if first is not None:
            self.backup_list.setCurrentItem(first)
        self.message.setText(
            self.tr("%n file(s) kept.", "", len(self._backups))
            if self._backups
            else self.tr("No files were kept for this account.")
        )
        self._update_buttons()

    def open_selected_folder(self) -> None:
        """Show the folder holding the selected file in the file manager."""
        backup = self.selected()
        if backup is None:
            return
        folder = backup.file.parent
        if not folder.is_dir():
            problem = self.tr("The folder {folder} no longer exists.")
        elif not self._open_folder(folder):
            problem = self.tr("The file manager could not be opened for {folder}.")
        else:
            return
        QMessageBox.warning(self, self.tr("Open Folder"), problem.format(folder=folder))

    def restore_selected(self) -> None:
        """Put the selected file back in the account's folder, if confirmed."""
        profile, backup = self.current_account(), self.selected()
        if self._restore is None or profile is None or backup is None:
            return
        if self._is_running(profile):
            self._update_buttons()
            QMessageBox.information(
                self, self.tr("Restore"), self._running_explanation()
            )
            return
        target = profile.account.sync_target.local_path.joinpath(*backup.path.parts)
        if profile.account.sync_target.direction is SyncDirection.DOWNLOAD_ONLY:
            next_run = self.tr(
                "This account only downloads: the next synchronization "
                "replaces it again with the online version."
            )
        else:
            next_run = self.tr(
                "The next synchronization sends it online, in place of the "
                "online version."
            )
        answer = QMessageBox.question(
            self,
            self.tr("Restore"),
            self.tr(
                "Put this kept copy back as {target}?\n\nA file already "
                "there is kept as a new backup first, so nothing is lost. "
                "{next_run}"
            ).format(target=target, next_run=next_run),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            replaced = self._restore(profile, backup)
        except OSError as error:
            QMessageBox.warning(
                self,
                self.tr("Cannot Restore"),
                self.tr("{file} was not restored: {error}").format(
                    file=backup.path, error=error.strerror or error
                ),
            )
            self.refresh()
            return
        self.refresh()
        done = self.tr("{file} was restored.").format(file=backup.path)
        if replaced is not None:
            done += " " + self.tr("The file that was there is now the newest backup.")
        self.message.setText(done)

    def trash_selected(self) -> None:
        """Move the selected files to the trash, if confirmed."""
        profile, chosen = self.current_account(), self.selected_backups()
        if self._trash is None or profile is None or not chosen:
            return
        if self._is_running(profile):
            self._update_buttons()
            QMessageBox.information(
                self, self.tr("Move to Trash"), self._running_explanation()
            )
            return
        answer = QMessageBox.question(
            self,
            self.tr("Move to Trash"),
            self.tr(
                "Move %n kept file(s) to the trash?\n\nThey can be "
                "recovered from the trash until it is emptied.",
                "",
                len(chosen),
            ),
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            moved = self._trash(chosen)
        except OSError as error:
            done = getattr(error, "moved", 0)
            QMessageBox.warning(
                self,
                self.tr("Cannot Move to Trash"),
                self.tr("%n file(s) were moved to the trash.", "", done)
                + " "
                + self.tr("The others were left in place: {error}").format(
                    error=error.strerror or error
                ),
            )
            self.refresh()
            return
        self.refresh()
        self.message.setText(self.tr("%n file(s) were moved to the trash.", "", moved))

    def _running_explanation(self) -> str:
        return self.tr(
            "This account is synchronizing. Restore or move files to the "
            "trash when the run has finished."
        )

    def _update_buttons(self) -> None:
        selected = self.selected() is not None
        self.open_folder_button.setEnabled(selected)
        profile = self.current_account()
        running = profile is not None and self._is_running(profile)
        self.restore_button.setEnabled(selected and not running)
        self.trash_button.setEnabled(bool(self.selected_backups()) and not running)
        explanation = self._running_explanation() if running else ""
        self.restore_button.setToolTip(explanation)
        self.trash_button.setToolTip(explanation)
