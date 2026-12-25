"""The application's main window."""

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QSize, QTimer, QUrl, Signal, SignalInstance
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QCloseEvent,
    QDesktopServices,
    QKeySequence,
)
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QWidget,
)

from cloudsync_gui.application.accounts import (
    AuthorizationResult,
    AuthorizationSession,
)
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    AccountStorage,
    ConflictPolicy,
    FolderChecker,
    GoogleExportFormat,
    Language,
    NotificationPreferences,
    ProviderType,
    SyncStatus,
    TransferProgress,
    needs_the_user,
    supports_conflict_policy,
    supports_selection,
)
from cloudsync_gui.presentation.dialogs import (
    AccountWizard,
    DeletionLimitDialog,
    DirectionDialog,
    FolderSelectionDialog,
    IntervalDialog,
    ProviderSelectionDialog,
    RemoveAccountDialog,
    SelectAccountDialog,
    SignInDialog,
)
from cloudsync_gui.presentation.dialogs.folder_selection_dialog import ListFolders
from cloudsync_gui.presentation.dialogs.provider_limitations_dialog import (
    ProviderLimitationsDialog,
)
from cloudsync_gui.presentation.dialogs.settings_dialog import SettingsDialog
from cloudsync_gui.presentation.labels import provider_label
from cloudsync_gui.presentation.themes import Theme, apply_theme
from cloudsync_gui.presentation.views.activity import ActivityPage, LoadHistory
from cloudsync_gui.presentation.views.dashboard import DashboardPage
from cloudsync_gui.presentation.views.pages import Page, PlaceholderPage, SettingsPage

DEFAULT_SIZE = QSize(960, 640)
MINIMUM_SIZE = QSize(720, 480)
SIDEBAR_WIDTH = 180
SIDEBAR_ITEM_HEIGHT = 36


class MainWindow(QMainWindow):
    """Hosts the menu bar, the navigation sidebar, the pages and the status bar."""

    export_logs_requested = Signal(object)
    """Emitted with the destination chosen for a sanitized log export."""
    autostart_change_requested = Signal(bool)
    register_desktop_requested = Signal()

    account_created = Signal(object, object)
    """Emitted when the user finishes the wizard, with the new AccountProfile
    and the user's own OAuthClient (or None). The client is passed apart
    because, unlike the profile, its secret must not be saved with it."""
    start_sync_requested = Signal(object)
    """Emitted with the AccountProfile to synchronize continuously."""
    stop_sync_requested = Signal(object)
    """Emitted with the AccountProfile whose synchronization should stop."""
    quit_requested = Signal()
    """Emitted when the user confirms quitting while accounts synchronize;
    the receiver stops them cleanly and then quits."""
    sync_now_requested = Signal(object)
    """Emitted with the AccountProfile the user wants to synchronize once."""
    direction_change_requested = Signal(object, str, bool)
    """Emitted with the AccountProfile, the new SyncDirection value and
    whether the user confirmed a change that can lose files."""
    interval_change_requested = Signal(object, int)
    """Emitted with the AccountProfile and its new interval in seconds."""
    deletion_limit_change_requested = Signal(object, int)
    """Emitted with the AccountProfile and its new deletion limit."""
    selection_change_requested = Signal(object, object)
    """Emitted with the AccountProfile and the SelectiveSync chosen for it."""
    google_export_change_requested = Signal(object, object)
    conflict_policy_change_requested = Signal(object, object)
    """(AccountProfile, ConflictPolicy) chosen in the menu (D33)."""
    attention_requested = Signal(object)
    """The AccountProfile whose stopped state the user wants to fix."""
    conflicts_requested = Signal()
    """The user wants to see the conflicts (FR-08)."""
    backups_requested = Signal()
    """The user wants to see the files kept aside (D37)."""
    compatibility_check_requested = Signal(object)
    """The account (an AccountProfile) whose items to check (D31)."""
    """Emitted with the account and its chosen document export format."""
    reauthentication_requested = Signal(object)
    """Emitted with the AccountProfile the user wants to sign in again."""
    account_removal_requested = Signal(object, bool)
    """Emitted with the AccountProfile the user confirmed to remove, and
    whether to also revoke the service's access."""
    theme_changed = Signal(str)
    """Emitted with the Theme value after the user picks a theme."""
    notification_preferences_changed = Signal(object)
    """Emitted with the NotificationPreferences after the user changes them."""
    language_changed = Signal(object)
    """Emitted with the Language the user chose; it applies after a restart."""
    single_instance_changed = Signal(bool)
    """Emitted when the user allows or forbids running a second copy."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        list_accounts: Callable[[], list[AccountProfile]] = list,
        protected_folders: Sequence[Path] = (),
        check_folder: FolderChecker | None = None,
        can_revoke: Callable[[ProviderType], bool] = lambda _: False,
        active_accounts: Callable[[], list[AccountProfile]] = list,
        stoppable_accounts: Callable[[], list[AccountProfile]] | None = None,
        manage_access_urls: Mapping[ProviderType, str] | None = None,
        browse_folders: Callable[[AccountProfile], ListFolders] | None = None,
        status_of: Callable[[AccountProfile], SyncStatus] | None = None,
        load_history: LoadHistory | None = None,
        tray_available: Callable[[], bool] = lambda: False,
        autostart_enabled: bool = False,
    ) -> None:
        super().__init__(parent)
        self._status_of = status_of or (
            lambda profile: SyncStatus(account_id=profile.id)
        )
        self._load_history = load_history or (lambda _provider, done: done([]))
        self._tray_available = tray_available
        self._quitting = False
        self._browse_folders = browse_folders
        self._list_accounts = list_accounts
        self._protected_folders = tuple(protected_folders)
        self._check_folder = check_folder
        self._can_revoke = can_revoke
        self._active_accounts = active_accounts
        # Running now, or kept in sync by the scheduler between runs.
        self._stoppable_accounts = stoppable_accounts or active_accounts
        self._manage_access_urls = dict(manage_access_urls or {})
        self._notification_preferences = NotificationPreferences()
        self._language = Language.SYSTEM
        self._single_instance = True
        self.setObjectName("mainWindow")
        self.setMinimumSize(MINIMUM_SIZE)
        self.resize(DEFAULT_SIZE)

        self.add_account_action = self._create_add_account_action()
        self.start_sync_action = self._create_start_sync_action()
        self.sync_now_action = self._create_sync_now_action()
        self.stop_sync_action = self._create_stop_sync_action()
        self.direction_action = self._create_direction_action()
        self.interval_action = self._create_interval_action()
        self.deletion_limit_action = self._create_deletion_limit_action()
        self.folders_action = self._create_folders_action()
        self.google_export_action = QAction(self.tr("Google Document Formats…"), self)
        self.google_export_action.triggered.connect(self.change_google_export)
        self.conflict_policy_action = QAction(self.tr("Conflict &Policy…"), self)
        self.conflict_policy_action.triggered.connect(self.change_conflict_policy)
        self.conflicts_action = QAction(self.tr("Co&nflicts…"), self)
        self.conflicts_action.triggered.connect(self.conflicts_requested)
        self.backups_action = QAction(self.tr("&Backups…"), self)
        self.backups_action.triggered.connect(self.backups_requested)
        self.compatibility_action = QAction(self.tr("Check &Compatibility…"), self)
        self.compatibility_action.triggered.connect(self.check_compatibility)
        self.sign_in_again_action = self._create_sign_in_again_action()
        self.remove_account_action = self._create_remove_account_action()
        self.export_logs_action = QAction(self.tr("&Export Logs…"), self)
        self.export_logs_action.triggered.connect(self.export_logs)
        self.autostart_action = QAction(self.tr("Start at &Login"), self)
        self.autostart_action.setCheckable(True)
        self.autostart_action.setChecked(autostart_enabled)
        self.autostart_action.triggered.connect(self.autostart_change_requested)
        self.register_desktop_action = QAction(
            self.tr("Add to Applications Menu"), self
        )
        self.register_desktop_action.triggered.connect(self.register_desktop_requested)
        self.quit_action = self._create_quit_action()
        self.about_action = self._create_about_action()
        self.limitations_action = QAction(self.tr("Cloud Service Limitations…"), self)
        self.limitations_action.triggered.connect(self.show_provider_limitations)
        self.theme_actions = self._create_theme_actions()
        self._build_menus()

        self.sidebar = QListWidget()
        self.pages = QStackedWidget()
        self._build_navigation()

        self.statusBar().showMessage(self.tr("Ready"))
        self.navigate_to(Page.DASHBOARD)

    @property
    def current_page(self) -> Page:
        """The page currently displayed."""
        return Page(self.pages.currentIndex())

    def navigate_to(self, page: Page) -> None:
        """Show ``page`` and select it in the sidebar."""
        self.sidebar.setCurrentRow(page)

    def add_account(self) -> None:
        """Ask for the service, then for the account's details."""
        chooser = ProviderSelectionDialog(list(ProviderType), self)
        accepted = chooser.exec() == ProviderSelectionDialog.DialogCode.Accepted
        provider = chooser.selected_provider
        _discard(chooser)
        if not accepted or provider is None:
            return

        wizard = AccountWizard(
            provider,
            self._list_accounts(),
            protected_folders=self._protected_folders,
            check_folder=self._check_folder,
            parent=self,
        )
        accepted = wizard.exec() == AccountWizard.DialogCode.Accepted
        profile = wizard.profile() if accepted else None
        client = wizard.oauth_client() if accepted else None
        _discard(wizard)
        if profile is not None:
            self.account_created.emit(profile, client)

    def start_sync(self) -> None:
        """Ask which account to keep synchronized continuously."""
        self._choose_account_for(
            self.start_sync_requested,
            title=self.tr("Start Synchronizing"),
            prompt=self.tr(
                "Choose the account to keep synchronized. Changes on either side "
                "are synchronized until you stop it or quit."
            ),
            action=self.tr("Start"),
            empty=self.tr("There is no account to synchronize."),
        )

    def _choose_account_for(
        self,
        signal: SignalInstance,
        *,
        title: str,
        prompt: str,
        action: str,
        empty: str,
    ) -> None:
        profiles = self._list_accounts()
        if not profiles:
            QMessageBox.information(self, title, empty)
            return
        dialog = SelectAccountDialog(
            profiles, title=title, prompt=prompt, action=action, parent=self
        )
        accepted = dialog.exec() == SelectAccountDialog.DialogCode.Accepted
        profile = dialog.selected_profile
        _discard(dialog)
        if accepted:
            signal.emit(profile)

    def show_open_conflicts(self, count: int) -> None:
        """Show how many conflicts await a decision, in the menu and status bar."""
        if count:
            self.conflicts_action.setText(
                self.tr("Co&nflicts ({count})…").format(count=count)
            )
            self.statusBar().showMessage(
                self.tr(
                    "%n file(s) were changed on both sides and need a "
                    "decision: File > Conflicts.",
                    "",
                    count,
                )
            )
        else:
            self.conflicts_action.setText(self.tr("Co&nflicts…"))

    def check_compatibility(self) -> None:
        """Ask which account's items to check for what cannot be synchronized."""
        self._choose_account_for(
            self.compatibility_check_requested,
            title=self.tr("Check Compatibility"),
            prompt=self.tr(
                "Choose the account to check. Items that cannot be synchronized "
                "as they are, such as unsupported names or documents, are "
                "listed. Nothing is changed."
            ),
            action=self.tr("Check"),
            empty=self.tr("There is no account to check."),
        )

    def stop_sync(self) -> None:
        """Ask which running synchronization to stop."""
        title = self.tr("Stop Synchronizing")
        running = self._stoppable_accounts()
        if not running:
            QMessageBox.information(
                self, title, self.tr("No account is synchronizing.")
            )
            return
        profile = running[0]
        if len(running) > 1:
            chooser = SelectAccountDialog(
                running,
                title=title,
                prompt=self.tr("Choose the synchronization to stop."),
                action=self.tr("Stop"),
                parent=self,
            )
            accepted = chooser.exec() == SelectAccountDialog.DialogCode.Accepted
            profile = chooser.selected_profile
            _discard(chooser)
            if not accepted:
                return
        self.stop_sync_requested.emit(profile)

    def request_quit(self) -> bool:
        """Quit, after confirmation if accounts are still synchronizing.

        Returns whether quitting goes ahead.
        """
        running = self._active_accounts()
        if not running:
            self._quitting = True
            QApplication.quit()
            return True
        answer = QMessageBox.question(
            self,
            self.tr("Quit CloudSync GUI?"),
            self.tr(
                "%n account(s) are synchronizing. They will be stopped "
                "cleanly first, which can take a few seconds.",
                "",
                len(running),
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        self._quitting = True
        self.quit_requested.emit()
        return True

    def quit_without_asking(self) -> None:
        """Quitting was decided elsewhere (the system asked the application
        to end): close once the accounts have stopped, never to the tray."""
        self._quitting = True

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt name
        if self._quitting:
            if self._active_accounts():
                event.ignore()
            else:
                event.accept()
            return
        if self._tray_available():
            self.hide()
            event.ignore()
            return
        if self._active_accounts() and not self.request_quit():
            event.ignore()
            return
        if self._active_accounts():
            # Quitting is under way; the window closes when it is done.
            event.ignore()
            return
        event.accept()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 - Qt name
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            QTimer.singleShot(0, self._hide_minimized_to_tray)

    def _hide_minimized_to_tray(self) -> None:
        if not self._quitting and self.isMinimized() and self._tray_available():
            self.hide()

    def sync_now(self) -> None:
        """Ask which account to synchronize once, right now."""
        profiles = self._list_accounts()
        if not profiles:
            QMessageBox.information(
                self,
                self.tr("Synchronize Now"),
                self.tr("There is no account to synchronize."),
            )
            return
        dialog = SelectAccountDialog(
            profiles,
            title=self.tr("Synchronize Now"),
            prompt=self.tr(
                "Choose the account to synchronize once. Progress is shown in "
                "the status bar."
            ),
            action=self.tr("Synchronize"),
            parent=self,
        )
        accepted = dialog.exec() == SelectAccountDialog.DialogCode.Accepted
        profile = dialog.selected_profile
        _discard(dialog)
        if accepted:
            self.sync_now_requested.emit(profile)

    def change_direction(self) -> None:
        """Pick an account, then its new direction after seeing the risks."""
        profiles = self._list_accounts()
        if not profiles:
            QMessageBox.information(
                self,
                self.tr("Synchronization Direction"),
                self.tr("There is no account to change."),
            )
            return
        profile = profiles[0]
        if len(profiles) > 1:
            chooser = SelectAccountDialog(
                profiles,
                title=self.tr("Synchronization Direction"),
                prompt=self.tr("Choose the account whose direction to change."),
                action=self.tr("Continue"),
                parent=self,
            )
            accepted = chooser.exec() == SelectAccountDialog.DialogCode.Accepted
            profile = chooser.selected_profile
            _discard(chooser)
            if not accepted:
                return
        dialog = DirectionDialog(profile, parent=self)
        accepted = dialog.exec() == DirectionDialog.DialogCode.Accepted
        direction, confirmed = dialog.selected_direction, dialog.confirmed
        _discard(dialog)
        if accepted:
            self.direction_change_requested.emit(profile, direction.value, confirmed)

    def change_interval(self) -> None:
        """Pick an account, then how often it checks the cloud."""
        profile = self._pick_one(
            title=self.tr("Synchronization Interval"),
            prompt=self.tr("Choose the account whose interval to change."),
        )
        if profile is None:
            return
        dialog = IntervalDialog(profile, parent=self)
        accepted = dialog.exec() == IntervalDialog.DialogCode.Accepted
        seconds = dialog.seconds
        _discard(dialog)
        if accepted and seconds != profile.account.sync_target.interval_seconds:
            self.interval_change_requested.emit(profile, seconds)

    def change_deletion_limit(self) -> None:
        """Pick an account, then above how many deletions its runs stop."""
        profile = self._pick_one(
            title=self.tr("Deletion Limit"),
            prompt=self.tr("Choose the account whose deletion limit to change."),
        )
        if profile is None:
            return
        dialog = DeletionLimitDialog(profile, parent=self)
        accepted = dialog.exec() == DeletionLimitDialog.DialogCode.Accepted
        limit = dialog.chosen_limit
        _discard(dialog)
        if accepted and limit != profile.account.deletion_limit:
            self.deletion_limit_change_requested.emit(profile, limit)

    def choose_folders(self) -> None:
        """Pick an account, then which of its folders are synchronized."""
        title = self.tr("Choose Folders")
        profile = self._pick_one(
            title=title, prompt=self.tr("Choose the account whose folders to choose.")
        )
        if profile is None:
            return
        if self._browse_folders is None or not supports_selection(profile.provider):
            QMessageBox.information(
                self,
                title,
                self.tr(
                    "Choosing folders is not available for '{name}' in this "
                    "version yet."
                ).format(name=profile.display_name),
            )
            return
        dialog = FolderSelectionDialog(
            profile, self._browse_folders(profile), parent=self
        )
        accepted = dialog.exec() == FolderSelectionDialog.DialogCode.Accepted
        selection = dialog.selection
        _discard(dialog)
        if (
            accepted
            and selection is not None
            and selection != profile.account.sync_target.selection
        ):
            self.selection_change_requested.emit(profile, selection)

    def change_google_export(self) -> None:
        """Choose how native Google documents appear on this computer."""
        title = self.tr("Google Document Formats")
        profile = self._pick_one(
            title=title, prompt=self.tr("Choose a Google Drive account.")
        )
        if profile is None:
            return
        if profile.provider is not ProviderType.GOOGLE_DRIVE:
            QMessageBox.information(
                self, title, self.tr("Choose a Google Drive account.")
            )
            return
        choices = (
            (self.tr("Office documents (DOCX, XLSX, PPTX)"), GoogleExportFormat.OFFICE),
            (self.tr("OpenDocument (ODT, ODS, ODP)"), GoogleExportFormat.OPEN_DOCUMENT),
            (self.tr("Links to online documents"), GoogleExportFormat.LINKS),
        )
        current = next(
            i
            for i, (_, value) in enumerate(choices)
            if value is profile.account.sync_target.google_export_format
        )
        chosen, accepted = QInputDialog.getItem(
            self,
            title,
            self.tr("Export Google documents as:"),
            [label for label, _ in choices],
            current,
            False,
        )
        if not accepted:
            return
        export_format = next(value for label, value in choices if label == chosen)
        if export_format is profile.account.sync_target.google_export_format:
            return
        answer = QMessageBox.warning(
            self,
            title,
            self.tr(
                "Changing formats changes local filenames. Existing exported files "
                "remain on this computer and may be uploaded as separate files. "
                "Two-way synchronization will require a new full comparison. "
                "Links cannot be edited locally; deleting one in two-way sync "
                "can delete the online document. Continue?"
            ),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.google_export_change_requested.emit(profile, export_format)

    def change_conflict_policy(self) -> None:
        """Choose what the engine does by itself with a conflict (D33)."""
        title = self.tr("Conflict Policy")
        profile = self._pick_one(title=title, prompt=self.tr("Choose an account."))
        if profile is None:
            return
        if not supports_conflict_policy(profile.provider):
            QMessageBox.information(
                self,
                title,
                self.tr(
                    "The OneDrive client decides conflicts itself, and this "
                    "cannot be changed safely: the online version keeps the "
                    "file's name, and this computer's version is kept beside "
                    "it as a copy named “…-safeBackup-0001”. Both are listed "
                    "in File > Conflicts, where you choose what to keep."
                ),
            )
            return
        choices = (
            (
                self.tr("Ask me (keep both versions until I decide)"),
                ConflictPolicy.ASK,
            ),
            (self.tr("The more recently changed version wins"), ConflictPolicy.NEWER),
            (self.tr("This computer's version wins"), ConflictPolicy.LOCAL),
            (self.tr("The online version wins"), ConflictPolicy.ONLINE),
        )
        current = next(
            i
            for i, (_, value) in enumerate(choices)
            if value is profile.account.sync_target.conflict_policy
        )
        chosen, accepted = QInputDialog.getItem(
            self,
            title,
            self.tr(
                "When a file was changed on both sides:\n"
                "(The other version is always kept, renamed, and listed in "
                "File > Conflicts.)"
            ),
            [label for label, _ in choices],
            current,
            False,
        )
        if not accepted:
            return
        policy = next(value for label, value in choices if label == chosen)
        if policy is not profile.account.sync_target.conflict_policy:
            self.conflict_policy_change_requested.emit(profile, policy)

    def _pick_one(self, *, title: str, prompt: str) -> AccountProfile | None:
        """The only account, or the one the user picks; None if cancelled."""
        profiles = self._list_accounts()
        if not profiles:
            QMessageBox.information(self, title, self.tr("There is no account yet."))
            return None
        if len(profiles) == 1:
            return profiles[0]
        chooser = SelectAccountDialog(
            profiles,
            title=title,
            prompt=prompt,
            action=self.tr("Continue"),
            parent=self,
        )
        accepted = chooser.exec() == SelectAccountDialog.DialogCode.Accepted
        profile = chooser.selected_profile
        _discard(chooser)
        return profile if accepted else None

    def sign_in_again(self) -> None:
        """Ask which account to sign in again, e.g. after its sign-in expired."""
        profiles = self._list_accounts()
        if not profiles:
            QMessageBox.information(
                self,
                self.tr("Sign In Again"),
                self.tr("There is no account to sign in."),
            )
            return
        dialog = SelectAccountDialog(
            profiles,
            title=self.tr("Sign In Again"),
            prompt=self.tr(
                "Choose the account to sign in again. Its current sign-in is kept "
                "until the new one succeeds."
            ),
            action=self.tr("Sign In"),
            parent=self,
        )
        accepted = dialog.exec() == SelectAccountDialog.DialogCode.Accepted
        profile = dialog.selected_profile
        _discard(dialog)
        if accepted:
            self.reauthentication_requested.emit(profile)

    def remove_account(self) -> None:
        """Ask which account to remove and confirm what that means."""
        profiles = self._list_accounts()
        if not profiles:
            QMessageBox.information(
                self,
                self.tr("Remove Account"),
                self.tr("There is no account to remove."),
            )
            return
        dialog = RemoveAccountDialog(
            profiles,
            can_revoke=self._can_revoke,
            manage_access_urls=self._manage_access_urls,
            parent=self,
        )
        accepted = dialog.exec() == RemoveAccountDialog.DialogCode.Accepted
        profile, revoke = dialog.selected_profile, dialog.revoke_access
        _discard(dialog)
        if accepted:
            self.account_removal_requested.emit(profile, revoke)

    def sign_in(
        self,
        profile: AccountProfile,
        session: AuthorizationSession,
        *,
        response_placeholder: str = "",
    ) -> AuthorizationResult:
        """Show the sign-in dialog for ``profile`` and wait until it closes."""
        dialog = SignInDialog(
            session,
            account_name=profile.display_name,
            service_name=provider_label(profile.provider),
            response_placeholder=response_placeholder,
            parent=self,
        )
        dialog.exec()
        result = dialog.result_of_sign_in
        _discard(dialog)
        return result or AuthorizationResult.failure(self.tr("Sign-in was cancelled."))

    def _create_start_sync_action(self) -> QAction:
        action = QAction(self.tr("S&tart Synchronizing…"), self)
        action.triggered.connect(self.start_sync)
        return action

    def _create_stop_sync_action(self) -> QAction:
        action = QAction(self.tr("St&op Synchronizing…"), self)
        action.triggered.connect(self.stop_sync)
        return action

    def _create_sync_now_action(self) -> QAction:
        action = QAction(self.tr("&Synchronize Now…"), self)
        action.setShortcut(QKeySequence.StandardKey.Refresh)
        action.triggered.connect(self.sync_now)
        return action

    def _create_direction_action(self) -> QAction:
        action = QAction(self.tr("Change Synchronization &Direction…"), self)
        action.triggered.connect(self.change_direction)
        return action

    def _create_interval_action(self) -> QAction:
        action = QAction(self.tr("Change Synchronization &Interval…"), self)
        action.triggered.connect(self.change_interval)
        return action

    def _create_deletion_limit_action(self) -> QAction:
        action = QAction(self.tr("Change De&letion Limit…"), self)
        action.triggered.connect(self.change_deletion_limit)
        return action

    def _create_folders_action(self) -> QAction:
        action = QAction(self.tr("Choose &Folders…"), self)
        action.triggered.connect(self.choose_folders)
        return action

    def _create_sign_in_again_action(self) -> QAction:
        action = QAction(self.tr("Sign In A&gain…"), self)
        action.triggered.connect(self.sign_in_again)
        return action

    def _create_remove_account_action(self) -> QAction:
        action = QAction(self.tr("&Remove Account…"), self)
        action.triggered.connect(self.remove_account)
        return action

    def _create_add_account_action(self) -> QAction:
        action = QAction(self.tr("&Add Account…"), self)
        action.setShortcut(QKeySequence.StandardKey.New)
        action.triggered.connect(self.add_account)
        return action

    def set_theme(self, theme: Theme) -> None:
        """Apply ``theme`` to the application and tick it in the menu."""
        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, theme)
        self.theme_actions[theme].setChecked(True)
        self.theme_changed.emit(theme)

    @property
    def notification_preferences(self) -> NotificationPreferences:
        """Which desktop notifications the user wants shown."""
        return self._notification_preferences

    def set_notification_preferences(
        self, preferences: NotificationPreferences
    ) -> None:
        """Keep ``preferences`` as the current ones and announce a change."""
        if preferences == self._notification_preferences:
            return
        self._notification_preferences = preferences
        self.notification_preferences_changed.emit(preferences)

    @property
    def language(self) -> Language:
        """The language the user chose for the next start."""
        return self._language

    def set_language(self, language: Language) -> None:
        """Keep ``language`` as the chosen one and announce a change."""
        if language is self._language:
            return
        self._language = language
        self.language_changed.emit(language)

    @property
    def single_instance(self) -> bool:
        """Whether starting the application again only shows this window."""
        return self._single_instance

    def set_single_instance(self, enabled: bool) -> None:
        """Keep ``enabled`` as the current choice and announce a change."""
        if enabled is self._single_instance:
            return
        self._single_instance = enabled
        self.single_instance_changed.emit(enabled)

    def show_settings_dialog(self) -> None:
        current = next(
            theme for theme, action in self.theme_actions.items() if action.isChecked()
        )
        dialog = SettingsDialog(
            current,
            self._notification_preferences,
            self,
            language=self._language,
            single_instance=self._single_instance,
        )
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        chosen, notifications = dialog.theme, dialog.notifications
        language, single_instance = dialog.language, dialog.single_instance
        _discard(dialog)
        if not accepted:
            return
        if chosen is not current:
            self.set_theme(chosen)
        self.set_notification_preferences(notifications)
        self.set_language(language)
        self.set_single_instance(single_instance)

    def _create_theme_actions(self) -> dict[Theme, QAction]:
        names = {
            Theme.SYSTEM: self.tr("&System"),
            Theme.LIGHT: self.tr("&Light"),
            Theme.DARK: self.tr("&Dark"),
        }
        group = QActionGroup(self)
        group.setExclusive(True)
        actions: dict[Theme, QAction] = {}
        for theme in Theme:
            action = QAction(names[theme], group)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked, t=theme: self.set_theme(t))
            actions[theme] = action
        actions[Theme.SYSTEM].setChecked(True)
        return actions

    def _create_quit_action(self) -> QAction:
        action = QAction(self.tr("&Quit"), self)
        action.setShortcut(QKeySequence.StandardKey.Quit)
        action.triggered.connect(self.request_quit)
        return action

    def show_provider_limitations(self) -> None:
        """Show the known limitations of each supported cloud service."""
        dialog = ProviderLimitationsDialog(self)
        dialog.exec()
        _discard(dialog)

    def _create_about_action(self) -> QAction:
        action = QAction(self.tr("&About CloudSync GUI"), self)
        action.triggered.connect(self._show_about)
        return action

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu(self.tr("&File"))
        file_menu.addAction(self.add_account_action)
        file_menu.addAction(self.start_sync_action)
        file_menu.addAction(self.sync_now_action)
        file_menu.addAction(self.stop_sync_action)
        file_menu.addSeparator()
        file_menu.addAction(self.direction_action)
        file_menu.addAction(self.interval_action)
        file_menu.addAction(self.deletion_limit_action)
        file_menu.addAction(self.folders_action)
        file_menu.addAction(self.google_export_action)
        file_menu.addAction(self.compatibility_action)
        file_menu.addAction(self.conflicts_action)
        file_menu.addAction(self.conflict_policy_action)
        file_menu.addAction(self.backups_action)
        file_menu.addAction(self.sign_in_again_action)
        file_menu.addAction(self.remove_account_action)
        file_menu.addAction(self.export_logs_action)
        file_menu.addAction(self.register_desktop_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        view_menu = self.menuBar().addMenu(self.tr("&View"))
        view_menu.addAction(self.autostart_action)
        theme_menu = view_menu.addMenu(self.tr("&Theme"))
        for action in self.theme_actions.values():
            theme_menu.addAction(action)

        help_menu = self.menuBar().addMenu(self.tr("&Help"))
        help_menu.addAction(self.limitations_action)
        help_menu.addAction(self.about_action)

    def export_logs(self) -> None:
        filename, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export Logs"),
            "cloudsync-logs.txt",
            self.tr("Text files (*.txt);;All files (*)"),
        )
        if filename:
            self.export_logs_requested.emit(Path(filename))

    def _build_navigation(self) -> None:
        entries = {
            Page.DASHBOARD: (
                self.tr("Dashboard"),
                self.tr("No cloud accounts connected yet."),
            ),
            Page.ACTIVITY: (
                self.tr("Activity"),
                self.tr("Synchronization history will appear here."),
            ),
            Page.SETTINGS: (
                self.tr("Settings"),
                self.tr("Application settings will appear here."),
            ),
        }
        self.dashboard = DashboardPage()
        self.activity_page = ActivityPage(self._load_history, self._list_accounts)
        self.settings_page = SettingsPage()
        self.settings_page.edit_requested.connect(self.show_settings_dialog)
        self.dashboard.start_requested.connect(self.start_sync_requested)
        self.dashboard.stop_requested.connect(self.stop_sync_requested)
        self.dashboard.open_folder_requested.connect(self.open_local_folder)
        self.dashboard.attention_requested.connect(self.attention_requested)
        self.dashboard.start_all_requested.connect(self.start_all)
        self.dashboard.sync_all_requested.connect(self.sync_all_now)
        self.dashboard.stop_all_requested.connect(self.stop_all)
        for signal in (
            self.start_sync_requested,
            self.sync_now_requested,
            self.stop_sync_requested,
        ):
            signal.connect(
                lambda _: QTimer.singleShot(0, self._refresh_global_controls)
            )
        for page in Page:
            title, message = entries[page]
            item = QListWidgetItem(title, self.sidebar)
            item.setSizeHint(QSize(0, SIDEBAR_ITEM_HEIGHT))
            widget = {
                Page.DASHBOARD: self.dashboard,
                Page.ACTIVITY: self.activity_page,
                Page.SETTINGS: self.settings_page,
            }.get(page)
            self.pages.addWidget(
                widget if widget is not None else PlaceholderPage(message)
            )
        self.refresh_dashboard()

        self.sidebar.setObjectName("navigationSidebar")
        self.sidebar.setFixedWidth(SIDEBAR_WIDTH)
        self.sidebar.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.sidebar.currentRowChanged.connect(self._page_changed)

        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.pages, stretch=1)
        self.setCentralWidget(container)

    def _page_changed(self, index: int) -> None:
        if index == Page.ACTIVITY:
            self.activity_page.refresh()

    def refresh_dashboard(self) -> None:
        """Show the accounts as they are saved now (FR-05)."""
        self.dashboard.show_accounts(self._list_accounts(), self._status_of)
        self._refresh_global_controls()

    def show_status(self, status: SyncStatus) -> None:
        """An engine reported a new status for one account."""
        self.dashboard.show_status(status)
        QTimer.singleShot(0, self._refresh_global_controls)

    def _refresh_global_controls(self) -> None:
        profiles = self._list_accounts()
        stoppable = {p.id for p in self._stoppable_accounts()}
        self.dashboard.show_scheduled(frozenset(stoppable))
        eligible = [p for p in profiles if not needs_the_user(self._status_of(p))]
        self.dashboard.set_global_controls(
            can_start=any(
                p.id not in stoppable and not self._status_of(p).is_active
                for p in eligible
            ),
            can_sync=any(not self._status_of(p).is_active for p in eligible),
            can_stop=bool(stoppable),
        )

    def start_all(self) -> None:
        for profile in self._list_accounts():
            if profile.id not in {p.id for p in self._stoppable_accounts()}:
                status = self._status_of(profile)
                if not status.is_active and not needs_the_user(status):
                    self.start_sync_requested.emit(profile)
        self._refresh_global_controls()

    def sync_all_now(self) -> None:
        for profile in self._list_accounts():
            status = self._status_of(profile)
            if not status.is_active and not needs_the_user(status):
                self.sync_now_requested.emit(profile)
        self._refresh_global_controls()

    def stop_all(self) -> None:
        for profile in self._stoppable_accounts():
            self.stop_sync_requested.emit(profile)
        self._refresh_global_controls()

    def show_earlier_syncs(self, times: Mapping[AccountId, datetime]) -> None:
        """When each account last synchronized before the application started."""
        self.dashboard.show_earlier_syncs(times)

    def show_storage(self, account_id: AccountId, storage: AccountStorage) -> None:
        """New space figures for one account."""
        self.dashboard.show_storage(account_id, storage)

    def show_progress(
        self, account_id: AccountId, progress: TransferProgress | None
    ) -> None:
        """An engine reported how far an account's transfer is."""
        self.dashboard.show_progress(account_id, progress)

    def open_local_folder(self, profile: AccountProfile) -> None:
        """Show the account's local folder in the desktop's file manager."""
        folder = profile.account.sync_target.local_path
        if not folder.is_dir():
            QMessageBox.warning(
                self,
                self.tr("Open Folder"),
                self.tr("The folder {folder} does not exist.").format(folder=folder),
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            QMessageBox.warning(
                self,
                self.tr("Open Folder"),
                self.tr("The file manager could not be opened for {folder}.").format(
                    folder=folder
                ),
            )

    def _show_about(self) -> None:
        QMessageBox.about(
            self,
            self.tr("About CloudSync GUI"),
            self.tr(
                "<b>CloudSync GUI</b> {version}<br>"
                "Sync OneDrive and Google Drive on Linux.<br>"
                "Licensed under the GPL-3.0."
            ).format(version=QApplication.applicationVersion()),
        )


def _discard(dialog: QDialog) -> None:
    """Destroy a finished dialog now.

    A dialog opened with this window as parent would otherwise stay alive,
    hidden, until the window closes: one more for every use. Detaching it
    hands ownership back to Python, which frees it as soon as the caller's
    last reference goes away.
    """
    dialog.setParent(None)
