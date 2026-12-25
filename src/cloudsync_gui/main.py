"""Entry point: builds the application and starts the Qt event loop.

This is the composition root: the only place that creates concrete
implementations and connects the layers together.
"""

import logging
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from signal import Signals

from PySide6.QtCore import QCoreApplication, QSignalBlocker, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from cloudsync_gui.application.accounts import (
    AccountDisconnection,
    AuthorizationSession,
    DeletionLimitChange,
    DirectionChange,
    IntervalChange,
    RevocationResult,
)
from cloudsync_gui.application.accounts.conflict_policy_change import (
    ConflictPolicyChange,
)
from cloudsync_gui.application.accounts.google_export_change import GoogleExportChange
from cloudsync_gui.application.accounts.observed import ObservedAccountRepository
from cloudsync_gui.application.activity import ActivityRecorder
from cloudsync_gui.application.conflicts import ConflictCenter
from cloudsync_gui.application.errors import (
    ApplicationError,
    ConfigurationBackupError,
    EmptyFolderError,
)
from cloudsync_gui.application.safety import EmptyFolderGuard
from cloudsync_gui.application.scheduling import PeriodicScheduler
from cloudsync_gui.application.selection import FolderBrowsing, SelectionChange
from cloudsync_gui.application.storage import StorageOverview
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    MAX_PARALLEL_RUNS,
    AccountId,
    AccountProfile,
    AccountStorage,
    ApplicationSettings,
    CloudAccount,
    CompatibilityFailure,
    ConflictChoice,
    ConflictPolicy,
    GoogleExportFormat,
    KeptBackup,
    Language,
    NotificationPreferences,
    OAuthClient,
    PreviewFailure,
    ProviderType,
    SelectiveSync,
    SyncConflict,
    SyncDirection,
    SyncState,
    SyncStatus,
    Theme,
    TransferProgress,
    has_continuous_mode,
)
from cloudsync_gui.domain.models.activity import ActivityEvent
from cloudsync_gui.infrastructure.autostart import Autostart
from cloudsync_gui.infrastructure.background import in_thread
from cloudsync_gui.infrastructure.conflict_files import LocalConflictResolver
from cloudsync_gui.infrastructure.credentials import KeyringCredentialStore
from cloudsync_gui.infrastructure.desktop_entry import register_desktop_entry
from cloudsync_gui.infrastructure.file_reading import read_content
from cloudsync_gui.infrastructure.folders import (
    account_folder_problem,
    check_sync_folder,
    holds_files,
    overlapping_accounts,
    standard_folder_rules,
)
from cloudsync_gui.infrastructure.kept_backups import (
    current_file,
    find_safe_backups,
    list_kept_backups,
    restore_kept_backup,
    trash_kept_backups,
)
from cloudsync_gui.infrastructure.local_folders import list_local_folders
from cloudsync_gui.infrastructure.local_usage import measure_local
from cloudsync_gui.infrastructure.locations import (
    application_directories,
    folders_overlap,
    private_data_roots,
)
from cloudsync_gui.infrastructure.logs import LOGGER_NAME, configure_logging
from cloudsync_gui.infrastructure.logs.export import export_logs
from cloudsync_gui.infrastructure.mounts import mount_point_of
from cloudsync_gui.infrastructure.network import NetworkWatcher
from cloudsync_gui.infrastructure.permissions import (
    InsecureLocationError,
    enforce_private_trees,
)
from cloudsync_gui.infrastructure.persistence import (
    AccountStorageError,
    TomlAccountRepository,
)
from cloudsync_gui.infrastructure.persistence.activity import SqliteActivityRepository
from cloudsync_gui.infrastructure.persistence.activity_writer import ActivityWriter
from cloudsync_gui.infrastructure.persistence.config_backups import (
    ConfigBackupStore,
)
from cloudsync_gui.infrastructure.persistence.conflicts import JsonConflictStore
from cloudsync_gui.infrastructure.persistence.folder_history import (
    JsonFolderHistory,
)
from cloudsync_gui.infrastructure.persistence.settings import (
    SettingsStorageError,
    TomlSettingsRepository,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.google_drive import (
    ACCESS_CHECK_FILE,
    TWO_WAY_STOP_GRACE_PERIOD,
    GoogleAccessRevoker,
    GoogleDriveAccountCleanup,
    GoogleDriveAuthorization,
    GoogleDriveProvider,
    RcloneConfigStore,
    default_backup_root,
    detect_rclone,
    settings_for,
)
from cloudsync_gui.infrastructure.providers.google_drive import (
    VERSION_HISTORY_URL as GOOGLE_VERSION_HISTORY_URL,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    MANAGE_ACCESS_URL as MICROSOFT_ACCESS_URL,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    REDIRECT_URI,
    OneDriveAccountCleanup,
    OneDriveAuthorization,
    OneDriveConfigStore,
    OneDriveProvider,
    detect_onedrive_client,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    VERSION_HISTORY_URL as MICROSOFT_VERSION_HISTORY_URL,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import (
    STOP_GRACE_PERIOD,
)
from cloudsync_gui.infrastructure.single_instance import (
    RunningInstance,
    claim_instance,
    show_running_instance,
)
from cloudsync_gui.infrastructure.termination import TerminationSignals
from cloudsync_gui.infrastructure.timers import qt_schedule
from cloudsync_gui.infrastructure.watching import WatchdogChangeMonitor
from cloudsync_gui.presentation.application import configure_application
from cloudsync_gui.presentation.dialogs import (
    BackupsDialog,
    CompatibilityDialog,
    ConflictsDialog,
    DeletionPastLimitDialog,
    OpenConflict,
    ReconciliationDialog,
)
from cloudsync_gui.presentation.dialogs.account_wizard import direction_labels
from cloudsync_gui.presentation.labels import folder_issue_message, status_message
from cloudsync_gui.presentation.localization import install_translations
from cloudsync_gui.presentation.notifications import DesktopNotifications
from cloudsync_gui.presentation.tray import ApplicationTray
from cloudsync_gui.presentation.views import MainWindow


def main() -> int:
    """Run the application and return its exit code."""
    app = QApplication(sys.argv)
    configure_application(app)

    # Before anything is read or written: whatever an engine or an older
    # version created with looser permissions becomes private again.
    try:
        tightened = enforce_private_trees(application_directories())
        insecure_location = None
    except InsecureLocationError as error:
        tightened, insecure_location = [], error

    try:
        log = configure_logging()
    except OSError:
        # Logging is useful, never essential: run on without the file.
        log = logging.getLogger(LOGGER_NAME)
    log.info("CloudSync GUI %s starting", app.applicationVersion())
    if tightened:
        log.info("Made %d settings file(s) private again", len(tightened))
    if insecure_location is not None:
        log.warning("Settings are not private: %s", insecure_location)

    settings_repository = TomlSettingsRepository()
    try:
        settings = settings_repository.load()
        settings_error = None
    except SettingsStorageError as error:
        log.warning("Could not load application settings: %s", error)
        settings, settings_error = ApplicationSettings(), error
    # Before any window: texts are translated as they are created (D34).
    log.info("Interface language: %s", install_translations(app, settings.language))

    # When the user wants one copy only, starting again shows the window
    # already open. The first copy listens even when the option is off, so
    # turning it on applies to the next start.
    instance: RunningInstance | None = None
    another_running = False
    try:
        instance = claim_instance(parent=app)
        another_running = instance is None
    except OSError as error:
        log.warning("Could not look for another running copy: %s", error)
    if another_running and settings.single_instance:
        if show_running_instance():
            log.info("Already running: showed the open window instead")
        else:
            log.warning("Already running, but the open copy did not answer")
            QMessageBox.information(
                None,
                QCoreApplication.translate("MainWindow", "Already running"),
                QCoreApplication.translate(
                    "MainWindow",
                    "CloudSync GUI is already running. Look for its window or "
                    "its icon in the system tray.",
                ),
            )
        return 0

    # Every saved change reaches the dashboard (FR-05), from wherever made.
    accounts_changed: list[Callable[[], None]] = []

    def account_saved() -> None:
        for listener in accounts_changed:
            listener()

    accounts = ObservedAccountRepository(TomlAccountRepository(), account_saved)
    # Copies of the settings, taken before every risky change (D22).
    config_backups = ConfigBackupStore()
    runner = QtProcessRunner()
    # No engine may outlive the application.
    app.aboutToQuit.connect(lambda: runner.shutdown())
    onedrive_configs = OneDriveConfigStore()
    # Connects to the Secret Service only when a secret is first needed.
    credentials = KeyringCredentialStore()
    rclone_configs = RcloneConfigStore(credentials=credentials)

    def list_accounts() -> list[AccountProfile]:
        # An unreadable file was already reported at start-up; offer an empty
        # list instead of crashing, and never overwrite that file.
        try:
            return accounts.list_all()
        except AccountStorageError:
            return []

    # Set once the window exists; engines report changes only after that.
    status_listeners: list[Callable[[SyncStatus], None]] = []

    def status_changed(status: SyncStatus) -> None:
        for listener in status_listeners:
            listener(status)

    # Files changed on both sides (FR-08): reported by the engines, kept per
    # account (D32), decided on in File > Conflicts.
    conflict_listeners: list[Callable[[tuple[SyncConflict, ...]], None]] = []

    def conflicts_reported(conflicts: tuple[SyncConflict, ...]) -> None:
        for listener in conflict_listeners:
            listener(conflicts)

    # How far running transfers are, for the dashboard's cards.
    progress_listeners: list[Callable[[AccountId, TransferProgress | None], None]] = []

    def progress_reported(
        account_id: AccountId, progress: TransferProgress | None
    ) -> None:
        for listener in progress_listeners:
            listener(account_id, progress)

    providers = ProviderFactory()
    providers.register(
        ProviderType.ONEDRIVE,
        lambda: OneDriveProvider(
            runner,
            onedrive_configs,
            on_status_changed=status_changed,
            on_conflicts=conflicts_reported,
            on_progress=progress_reported,
        ),
    )
    providers.register(
        ProviderType.GOOGLE_DRIVE,
        lambda: GoogleDriveProvider(
            runner,
            rclone_configs,
            on_status_changed=status_changed,
            on_conflicts=conflicts_reported,
            on_progress=progress_reported,
        ),
    )
    # Places no synchronized folder may be in (settings, keys, the system's
    # own folders, temporary ones), checked when an account is added and
    # before each of its runs.
    folder_rules = standard_folder_rules()

    def local_folder_problem(account: CloudAccount) -> str | None:
        folder = account.sync_target.local_path
        problem = account_folder_problem(
            account,
            [profile.account for profile in list_accounts()],
            folder_rules,
        )
        if problem is None:
            return None
        return folder_issue_message(
            problem.issue, folder, problem.other_account, problem.mount_point
        )

    # Never two runs on the same files, whichever accounts or engines.
    sync = SyncService(
        providers.get,
        accounts=lambda: [profile.account for profile in list_accounts()],
        folders_overlap=folders_overlap,
        folder_problem=local_folder_problem,
        emptied_folder=lambda account: empty_folders.problem(account),
        back_up=config_backups.back_up,
    )
    browsing = FolderBrowsing(providers.get, list_local_folders)
    conflict_resolver = LocalConflictResolver(default_backup_root())
    conflicts = ConflictCenter(
        JsonConflictStore(),
        conflict_resolver,
        state_of=lambda account: sync.status(account).state,
        clock=lambda: datetime.now(UTC),
        on_changed=lambda _account_id: show_open_conflicts(),
    )
    conflict_listeners.append(conflicts.record)

    def show_open_conflicts() -> None:
        # Engines report only once the window exists.
        window.show_open_conflicts(
            sum(len(conflicts.open_conflicts(p.id)) for p in list_accounts())
        )

    def saved_account(account_id: AccountId) -> CloudAccount | None:
        try:
            profile = accounts.get(account_id)
        except AccountStorageError:
            return None
        return profile.account if profile is not None else None

    activity_writer = ActivityWriter(SqliteActivityRepository)
    activity = ActivityRecorder(
        saved_account, activity_writer.record, lambda: datetime.now(UTC)
    )
    status_listeners.append(activity.on_status)
    app.aboutToQuit.connect(activity_writer.close)

    def load_activity(
        provider: ProviderType | None,
        done: Callable[[list[ActivityEvent] | str], None],
    ) -> None:
        def read() -> object:
            try:
                return SqliteActivityRepository().recent(provider=provider)
            except Exception:
                log.exception("Could not load synchronization activity")
                return "The activity database could not be read."

        def loaded(result: object) -> None:
            if isinstance(result, list):
                done(result)
            else:
                done(str(result))

        in_thread(read, loaded)

    # Keeps accounts in sync whose engine has no continuous mode (rclone),
    # watching their folders for local changes.
    local_changes = WatchdogChangeMonitor(
        lambda account_id, by_user: scheduler.on_local_change(account_id, by_user)
    )
    app.aboutToQuit.connect(lambda: local_changes.shutdown())
    scheduler = PeriodicScheduler(
        sync,
        saved_account,
        schedule=qt_schedule,
        clock=lambda: datetime.now(UTC),
        watcher=local_changes,
        max_parallel=MAX_PARALLEL_RUNS,
    )
    status_listeners.append(scheduler.on_status)
    # A run that failed offline is retried as soon as the network is back.
    NetworkWatcher(scheduler.on_network_available, app)
    # Remembers whether each folder had files at its last good run.
    empty_folders = EmptyFolderGuard(
        JsonFolderHistory(),
        # The two-way check file is the application's, not the user's.
        lambda folder: holds_files(folder, ignored=frozenset({ACCESS_CHECK_FILE})),
        saved_account,
    )
    status_listeners.append(empty_folders.on_status)
    continuous = {p for p in ProviderType if has_continuous_mode(p)}

    disconnection = AccountDisconnection(
        repository=accounts,
        status_of=sync.status,
        cleanups={
            ProviderType.ONEDRIVE: OneDriveAccountCleanup(onedrive_configs),
            ProviderType.GOOGLE_DRIVE: GoogleDriveAccountCleanup(rclone_configs),
        },
        revokers={ProviderType.GOOGLE_DRIVE: GoogleAccessRevoker(rclone_configs)},
        credentials=credentials,
        back_up=config_backups.back_up,
    )

    autostart = Autostart()
    try:
        autostart_enabled = autostart.is_enabled()
    except (OSError, UnicodeError) as error:
        log.warning("Could not read autostart entry: %s", error)
        autostart_enabled = False

    window = MainWindow(
        list_accounts=list_accounts,
        protected_folders=private_data_roots(),
        check_folder=lambda folder, direction, others: check_sync_folder(
            folder, direction, folder_rules, others=others, may_be_missing=True
        ),
        can_revoke=disconnection.can_revoke,
        active_accounts=lambda: sync.active(list_accounts()),
        stoppable_accounts=lambda: [
            profile
            for profile in list_accounts()
            if sync.status(profile.account).is_active
            or scheduler.is_scheduled(profile.id)
        ],
        manage_access_urls={ProviderType.ONEDRIVE: MICROSOFT_ACCESS_URL},
        # Both sides' folders: the selection applies to both (D26, D27).
        browse_folders=lambda profile: (
            lambda folder, on_done: browsing.list_both(profile.account, folder, on_done)
        ),
        status_of=lambda profile: sync.status(profile.account),
        load_history=load_activity,
        tray_available=QSystemTrayIcon.isSystemTrayAvailable,
        autostart_enabled=autostart_enabled,
    )
    window.set_theme(settings.theme)
    window.set_notification_preferences(settings.notifications)
    window.set_language(settings.language)
    window.set_single_instance(settings.single_instance)

    def store_settings(
        updated: ApplicationSettings, undo: Callable[[], None], title: str
    ) -> bool:
        """Save ``updated``; on failure call ``undo`` quietly and tell the user."""
        nonlocal settings
        try:
            settings_repository.save(updated)
        except SettingsStorageError as error:
            with QSignalBlocker(window):
                undo()
            QMessageBox.warning(window, title, str(error))
            return False
        settings = updated
        return True

    def save_theme(value: str) -> None:
        store_settings(
            replace(settings, theme=Theme(value)),
            lambda: window.set_theme(settings.theme),
            QCoreApplication.translate("MainWindow", "Theme not saved"),
        )

    def save_notifications(value: NotificationPreferences) -> None:
        store_settings(
            replace(settings, notifications=value),
            lambda: window.set_notification_preferences(settings.notifications),
            QCoreApplication.translate(
                "MainWindow", "Notification preferences not saved"
            ),
        )

    def save_language(value: Language) -> None:
        if store_settings(
            replace(settings, language=value),
            lambda: window.set_language(settings.language),
            QCoreApplication.translate("MainWindow", "Language not saved"),
        ):
            window.statusBar().showMessage(
                QCoreApplication.translate(
                    "MainWindow", "Restart CloudSync GUI to use the new language."
                ),
                10000,
            )

    def save_single_instance(value: bool) -> None:
        store_settings(
            replace(settings, single_instance=value),
            lambda: window.set_single_instance(settings.single_instance),
            QCoreApplication.translate("MainWindow", "Setting not saved"),
        )

    window.theme_changed.connect(save_theme)
    window.notification_preferences_changed.connect(save_notifications)
    window.language_changed.connect(save_language)
    window.single_instance_changed.connect(save_single_instance)
    tray = ApplicationTray(
        window,
        lambda: [
            (sync.status(profile.account), scheduler.is_scheduled(profile.id))
            for profile in list_accounts()
        ],
    )
    if instance is not None:
        instance.show_requested.connect(tray.show_window)

    def change_autostart(enabled: bool) -> None:
        try:
            autostart.set_enabled(enabled)
        except (OSError, UnicodeError, ValueError) as error:
            window.autostart_action.setChecked(not enabled)
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Autostart not changed"),
                str(error),
            )

    window.autostart_change_requested.connect(change_autostart)

    def register_desktop() -> None:
        try:
            register_desktop_entry()
        except (OSError, UnicodeError, ValueError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Application not registered"),
                str(error),
            )
        else:
            window.statusBar().showMessage(
                QCoreApplication.translate(
                    "MainWindow", "Added to the applications menu."
                ),
                5000,
            )

    window.register_desktop_requested.connect(register_desktop)
    app.aboutToQuit.connect(tray.tray.hide)
    accounts_changed.append(window.refresh_dashboard)
    accounts_changed.append(tray.refresh_status)
    status_listeners.append(lambda _status: tray.refresh_status())
    notifications = DesktopNotifications(
        tray.tray,
        saved_account,
        window,
        preferences=lambda: window.notification_preferences,
    )
    status_listeners.append(notifications.on_status)
    tray.tray.messageClicked.connect(tray.show_window)
    for signal in (window.start_sync_requested, window.stop_sync_requested):
        signal.connect(lambda _: QTimer.singleShot(0, tray.refresh_status))

    # Space each account takes here and in the cloud (FR-05), measured at
    # start, after each run, and for an account just added.
    storage = StorageOverview(
        providers.get,
        measure_local=measure_local,
        background=in_thread,
        clock=lambda: datetime.now(UTC),
        account_of=saved_account,
        on_changed=window.show_storage,
    )
    status_listeners.append(storage.on_status)

    def measure_new_accounts() -> None:
        for profile in list_accounts():
            if storage.known(profile.id) == AccountStorage():
                storage.refresh(profile.account, force_cloud=True)

    accounts_changed.append(measure_new_accounts)

    def save_account(profile: AccountProfile, client: OAuthClient | None) -> None:
        folder = profile.account.sync_target.local_path
        try:
            # Created now, so the first run finds it (a missing folder is
            # refused then: it may be a drive that is not mounted).
            folder.mkdir(parents=True, exist_ok=True)
            # Remembered, so a run notices when that drive is not mounted.
            profile = replace(
                profile,
                account=replace(
                    profile.account,
                    sync_target=replace(
                        profile.account.sync_target,
                        mount_point=mount_point_of(folder.resolve()),
                    ),
                ),
            )
        except OSError as error:
            QMessageBox.critical(
                window,
                QCoreApplication.translate("MainWindow", "Account not saved"),
                QCoreApplication.translate(
                    "MainWindow", "The folder {folder} could not be created: {error}"
                ).format(folder=folder, error=error.strerror or error),
            )
            return
        try:
            config_backups.back_up(f"before adding account '{profile.display_name}'")
            accounts.save(profile)
        except (AccountStorageError, ConfigurationBackupError) as error:
            QMessageBox.critical(
                window,
                QCoreApplication.translate("MainWindow", "Account not saved"),
                str(error),
            )
            return
        if client is not None:
            # Only in the account's private rclone.conf (0600), never in the
            # accounts file. Written now so a later sign-in still uses it.
            try:
                rclone_configs.write(profile.id, settings_for(profile.account, client))
            except (OSError, ValueError) as error:
                QMessageBox.critical(
                    window,
                    QCoreApplication.translate("MainWindow", "Google client not saved"),
                    str(error),
                )
                return
        sign_in(profile)

    def authorization_for(
        profile: AccountProfile, *, renew: bool
    ) -> tuple[AuthorizationSession, str] | str:
        """The sign-in session and the placeholder for the pasted address,
        or why the account cannot be signed in."""
        if profile.provider is ProviderType.ONEDRIVE:
            onedrive = detect_onedrive_client()
            if onedrive.executable is None or not onedrive.info.usable:
                return QCoreApplication.translate(
                    "MainWindow", "the OneDrive client is missing or too old."
                )
            session: AuthorizationSession = OneDriveAuthorization(
                profile.account,
                runner=runner,
                config_store=onedrive_configs,
                executable=onedrive.executable,
                renew=renew,
            )
            return session, f"{REDIRECT_URI}?code=…"

        rclone = detect_rclone()
        if rclone.executable is None or not rclone.info.usable:
            return rclone.info.unsupported_reason or QCoreApplication.translate(
                "MainWindow", "rclone is missing or too old."
            )
        session = GoogleDriveAuthorization(
            profile.account,
            runner=runner,
            config_store=rclone_configs,
            executable=rclone.executable,
            renew=renew,
        )
        return session, ""

    def sign_in(profile: AccountProfile, *, renew: bool = False) -> bool:
        """Sign the account in through the user; whether it worked."""
        name = profile.display_name
        prepared = authorization_for(profile, renew=renew)
        if isinstance(prepared, str):
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Cannot sign in"),
                QCoreApplication.translate(
                    "MainWindow", "Account '{name}' cannot be signed in: {reason}"
                ).format(name=name, reason=prepared),
            )
            return False

        session, placeholder = prepared
        result = window.sign_in(profile, session, response_placeholder=placeholder)
        if result.signed_in:
            message = QCoreApplication.translate(
                "MainWindow", "Account '{name}' is signed in."
            )
            asked_to_sign_in.discard(profile.id)
            storage.signed_in(profile.account)
        elif renew:
            message = QCoreApplication.translate(
                "MainWindow", "Account '{name}' was not signed in again."
            )
        else:
            message = QCoreApplication.translate(
                "MainWindow", "Account '{name}' was added but is not signed in."
            )
        if (
            result.signed_in
            and profile.provider is ProviderType.GOOGLE_DRIVE
            and not rclone_configs.is_encrypted(profile.id)
        ):
            message += " " + QCoreApplication.translate(
                "MainWindow",
                "No system keyring was found, so its sign-in is stored "
                "unencrypted, readable only by you.",
            )
        window.statusBar().showMessage(message.format(name=name))
        return result.signed_in

    def remove_account(profile: AccountProfile, revoke: bool) -> None:
        def revoked(result: RevocationResult) -> None:
            window.statusBar().showMessage(result.message)

        try:
            disconnection.disconnect(profile, revoke_access=revoke, on_revoked=revoked)
        except (ApplicationError, AccountStorageError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Account not removed"),
                str(error),
            )
            return
        scheduler.disable(profile.id)
        start_after_first_run.discard(profile.id)
        window.statusBar().showMessage(
            QCoreApplication.translate(
                "MainWindow",
                "Account '{name}' removed. Its files were kept in {folder}.",
            ).format(
                name=profile.display_name,
                folder=profile.account.sync_target.local_path,
            )
        )

    def show_status(status: SyncStatus) -> None:
        try:
            profile = accounts.get(status.account_id)
        except AccountStorageError:
            return
        name = profile.display_name if profile is not None else status.account_id
        window.statusBar().showMessage(status_message(name, status))

    asked_to_reconcile: set[AccountId] = set()
    # Accounts already asked whether to delete past their limit (D23).
    asked_past_limit: set[AccountId] = set()

    def emptied_on_purpose(profile: AccountProfile, error: EmptyFolderError) -> bool:
        """Ask whether an emptied folder may be synchronized (deleting online)."""
        answer = QMessageBox.warning(
            window,
            QCoreApplication.translate("MainWindow", "Folder emptied?"),
            QCoreApplication.translate(
                "MainWindow",
                "{error}\n\nIf you emptied it on purpose, synchronizing deletes "
                "the same files from the cloud as well. Synchronize '{name}' "
                "anyway?",
            ).format(error=error, name=profile.display_name),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return False
        empty_folders.accept_empty(profile.account)
        return True

    def sync_now(profile: AccountProfile) -> None:
        # Asked for by the user: a needed reconciliation is offered again,
        # as is a run past the deletion limit.
        asked_to_reconcile.discard(profile.id)
        asked_past_limit.discard(profile.id)
        try:
            sync.sync_now(profile.account)
        except EmptyFolderError as error:
            if emptied_on_purpose(profile, error):
                sync_now(profile)
        except ApplicationError as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Cannot synchronize"),
                str(error),
            )

    # Continuous accounts asked to start: if their first two-way run has to
    # be confirmed first, they start once it has completed.
    start_after_first_run: set[AccountId] = set()

    def start_sync(profile: AccountProfile) -> None:
        asked_to_reconcile.discard(profile.id)
        asked_past_limit.discard(profile.id)
        try:
            if has_continuous_mode(profile.provider):
                start_after_first_run.add(profile.id)
                sync.start(profile.account)
            else:
                scheduler.enable(profile.account)
        except EmptyFolderError as error:
            start_after_first_run.discard(profile.id)
            if emptied_on_purpose(profile, error):
                start_sync(profile)
        except ApplicationError as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Cannot synchronize"),
                str(error),
            )

    direction_change = DirectionChange(
        repository=accounts,
        status_of=sync.status,
        back_up=config_backups.back_up,
    )

    def change_direction(
        profile: AccountProfile, direction: str, confirmed: bool
    ) -> None:
        try:
            updated = direction_change.change(
                profile, SyncDirection(direction), confirmed=confirmed
            )
        except (ApplicationError, AccountStorageError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Direction not changed"),
                str(error),
            )
            return
        window.statusBar().showMessage(
            QCoreApplication.translate(
                "MainWindow", "'{name}' now synchronizes: {direction}"
            ).format(
                name=updated.display_name,
                direction=direction_labels()[updated.account.sync_target.direction],
            )
        )
        if updated.provider is ProviderType.GOOGLE_DRIVE and (
            SyncDirection.DOWNLOAD_ONLY
            in (profile.account.sync_target.direction, SyncDirection(direction))
        ):
            # The access Google granted no longer matches: sign in for the
            # new one right away rather than at the next synchronization.
            sign_in(updated)

    interval_change = IntervalChange(
        repository=accounts, back_up=config_backups.back_up
    )

    def change_interval(profile: AccountProfile, seconds: int) -> None:
        try:
            updated = interval_change.change(profile, seconds)
        except (ApplicationError, AccountStorageError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Interval not changed"),
                str(error),
            )
            return
        message = QCoreApplication.translate(
            "MainWindow", "'{name}' now checks the cloud every {minutes} min."
        )
        if scheduler.is_scheduled(updated.id):
            message += " " + QCoreApplication.translate(
                "MainWindow", "This applies after its next synchronization."
            )
        elif sync.status(updated.account).is_active:
            message += " " + QCoreApplication.translate(
                "MainWindow", "This applies the next time it starts."
            )
        window.statusBar().showMessage(
            message.format(name=updated.display_name, minutes=seconds // 60)
        )

    selection_change = SelectionChange(
        repository=accounts, status_of=sync.status, back_up=config_backups.back_up
    )

    def change_selection(profile: AccountProfile, selection: SelectiveSync) -> None:
        try:
            updated = selection_change.change(profile, selection)
        except (ApplicationError, AccountStorageError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Folders not changed"),
                str(error),
            )
            return
        window.statusBar().showMessage(
            QCoreApplication.translate(
                "MainWindow",
                "The folders of '{name}' changed. Its next synchronization first "
                "asks to compare both sides.",
            ).format(name=updated.display_name)
        )

    google_export_change = GoogleExportChange(
        repository=accounts, status_of=sync.status, back_up=config_backups.back_up
    )

    def change_google_export(
        profile: AccountProfile, value: GoogleExportFormat
    ) -> None:
        try:
            updated = google_export_change.change(profile, value)
        except (ApplicationError, AccountStorageError, ValueError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Format not changed"),
                str(error),
            )
            return
        window.statusBar().showMessage(
            QCoreApplication.translate(
                "MainWindow", "Document format changed for '{name}'."
            ).format(name=updated.display_name)
        )

    conflict_policy_change = ConflictPolicyChange(
        repository=accounts, back_up=config_backups.back_up
    )

    def change_conflict_policy(profile: AccountProfile, value: ConflictPolicy) -> None:
        try:
            updated = conflict_policy_change.change(profile, value)
        except (ApplicationError, AccountStorageError, ValueError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Policy not changed"),
                str(error),
            )
            return
        window.statusBar().showMessage(
            QCoreApplication.translate(
                "MainWindow",
                "Conflict policy changed for '{name}'; the next run uses it.",
            ).format(name=updated.display_name)
        )

    deletion_limit_change = DeletionLimitChange(
        repository=accounts, back_up=config_backups.back_up
    )

    def change_deletion_limit(profile: AccountProfile, limit: int) -> None:
        try:
            updated = deletion_limit_change.change(profile, limit)
        except (ApplicationError, AccountStorageError) as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Deletion limit not changed"),
                str(error),
            )
            return
        message = QCoreApplication.translate(
            "MainWindow", "'{name}' now stops above {limit} deletions."
        ).format(name=updated.display_name, limit=limit)
        if sync.status(updated.account).is_active:
            message += " " + QCoreApplication.translate(
                "MainWindow", "This applies the next time it starts."
            )
        window.statusBar().showMessage(message)

    def stop_sync(profile: AccountProfile) -> None:
        start_after_first_run.discard(profile.id)
        scheduler.disable(profile.id)
        sync.stop(profile.account)

    quitting = False

    def quit_gracefully() -> None:
        """Stop every synchronization cleanly, then quit when all ended."""
        nonlocal quitting
        if quitting:
            return
        quitting = True
        scheduler.disable_all()
        stopping = sync.stop_all(list_accounts())
        window.statusBar().showMessage(
            QCoreApplication.translate("MainWindow", "Stopping synchronization…")
        )
        log.info("Quitting: stopping %d synchronization(s)", len(stopping))

        def quit_when_done(_: SyncStatus | None = None) -> None:
            if not sync.active(stopping):
                app.quit()
                # Asked during a dialog shown before the event loop started:
                # quit() ends only the loops already running, so the main
                # one is ended again once it runs.
                QTimer.singleShot(0, app.quit)

        status_listeners.append(quit_when_done)

        def quit_anyway() -> None:
            # exit(), not quit(): the window refuses to close while accounts
            # are still active, and Qt 6 then cancels quit(). Whatever still
            # runs is stopped by the process runner on aboutToQuit.
            log.warning("Quitting although synchronization did not report its end")
            app.exit(0)

        # Engines that ignore the request are killed after their grace
        # period; this is only the last resort if something never reports.
        longest_grace = max(STOP_GRACE_PERIOD, TWO_WAY_STOP_GRACE_PERIOD)
        QTimer.singleShot(int((longest_grace + 5) * 1000), quit_anyway)
        quit_when_done()

    def start_automatically() -> None:
        if quitting:
            return
        try:
            profiles = accounts.list_all()
        except AccountStorageError:
            return
        start_after_first_run.update(
            profile.id
            for profile in profiles
            if profile.start_automatically and profile.provider in continuous
        )
        failures = sync.start_automatically(profiles, providers=continuous)
        for account_id, error in failures.items():
            log.warning("Account %s did not start: %s", account_id, error)
        for profile in profiles:
            if profile.start_automatically and profile.provider not in continuous:
                # In turn, not all at once; problems are logged by the scheduler.
                scheduler.enable(profile.account, wait_turn=True)
        tray.refresh_status()

    status_listeners.append(show_status)
    status_listeners.append(window.show_status)
    progress_listeners.append(window.show_progress)

    asked_to_sign_in: set[AccountId] = set()

    def offer_sign_in(status: SyncStatus) -> None:
        """Ask once per session when an engine reports an unusable sign-in."""
        if not status.sign_in_required or status.account_id in asked_to_sign_in:
            return
        asked_to_sign_in.add(status.account_id)
        try:
            profile = accounts.get(status.account_id)
        except AccountStorageError:
            return
        if profile is None:
            return
        answer = QMessageBox.question(
            window,
            QCoreApplication.translate("MainWindow", "Sign in again?"),
            QCoreApplication.translate(
                "MainWindow",
                "{error}\n\nSign in to '{name}' now? Nothing is synchronized for "
                "this account until then.",
            ).format(error=status.error_message, name=profile.display_name),
        )
        if answer == QMessageBox.StandardButton.Yes:
            sign_in(profile, renew=True)

    def offer_reconciliation(status: SyncStatus) -> None:
        """Explain the first two-way run and start it only if confirmed."""
        if (
            not status.reconciliation_required
            or status.account_id in asked_to_reconcile
        ):
            return
        asked_to_reconcile.add(status.account_id)
        try:
            profile = accounts.get(status.account_id)
        except AccountStorageError:
            return
        if profile is None:
            return
        dialog = ReconciliationDialog(
            profile,
            default_backup_root(),
            parent=window,
            reason=status.error_message,
        )
        # A dry run first (FR-07): the dialog shows what would change and
        # allows starting only once it has answered.
        try:
            dialog.preview_started(sync.preview(profile.account, dialog.show_preview))
        except ApplicationError as error:
            dialog.show_preview(PreviewFailure(str(error)))
        # And the items it would leave out (D31); a failure does not block.
        try:
            dialog.compatibility_started(
                sync.check_compatibility(profile.account, dialog.show_compatibility)
            )
        except ApplicationError as error:
            dialog.show_compatibility(CompatibilityFailure(str(error)))
        accepted = dialog.exec() == ReconciliationDialog.DialogCode.Accepted
        confirmed = dialog.confirmed
        wants_sign_in = dialog.wants_sign_in
        dialog.deleteLater()
        if wants_sign_in:
            # The dry run found the sign-in expired: renew it, then ask again
            # with a dry run that can answer.
            if sign_in(profile, renew=True):
                asked_to_reconcile.discard(profile.id)
                offer_reconciliation(status)
            return
        if not (accepted and confirmed):
            return
        try:
            sync.reconcile(profile.account, confirmed=True)
        except ApplicationError as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Cannot synchronize"),
                str(error),
            )
            return
        first_runs.add(profile.id)

    def open_conflicts() -> list[OpenConflict]:
        return [
            OpenConflict(profile, conflict, conflicts.choices(conflict))
            for profile in list_accounts()
            for conflict in conflicts.open_conflicts(profile.id)
        ]

    def conflict_history() -> list[tuple[AccountProfile, SyncConflict]]:
        return [
            (profile, conflict)
            for profile in list_accounts()
            for conflict in conflicts.history(profile.id)
        ]

    def show_conflicts() -> None:
        """List the conflicts and carry out the user's decisions (FR-08)."""
        dialog = ConflictsDialog(
            open_conflicts(),
            conflict_history(),
            parent=window,
            backup_folder=conflict_resolver.backup_root,
            read_content=read_content,
            background=in_thread,
        )

        def resolve(
            profile: AccountProfile, conflict: SyncConflict, choice: ConflictChoice
        ) -> None:
            try:
                conflicts.resolve(profile.account, conflict, choice)
            except ApplicationError as error:
                QMessageBox.warning(
                    dialog,
                    QCoreApplication.translate("MainWindow", "Cannot resolve"),
                    str(error),
                )
            dialog.show_conflicts(open_conflicts(), conflict_history())

        dialog.resolve_requested.connect(resolve)
        dialog.exec()
        dialog.deleteLater()

    def show_backups() -> None:
        """List the files kept aside for each account (D37)."""
        root = conflict_resolver.backup_root

        def list_backups(profile: AccountProfile) -> list[KeptBackup]:
            found = list_kept_backups(root, profile.id)
            if profile.provider is ProviderType.ONEDRIVE:
                local_folder = profile.account.sync_target.local_path
                found += find_safe_backups(local_folder, profile.id)
            return found

        dialog = BackupsDialog(
            list_accounts(),
            list_backups,
            parent=window,
            backup_root=root,
            restore=lambda profile, backup: restore_kept_backup(
                backup, profile.account.sync_target.local_path, root
            ),
            trash=lambda backups: trash_kept_backups(backups, root),
            is_running=lambda profile: sync.status(profile.account).is_active,
            background=in_thread,
            read_content=read_content,
            find_current=lambda profile, backup: current_file(
                backup, profile.account.sync_target.local_path
            ),
            version_history_urls={
                ProviderType.GOOGLE_DRIVE: GOOGLE_VERSION_HISTORY_URL,
                ProviderType.ONEDRIVE: MICROSOFT_VERSION_HISTORY_URL,
            },
        )
        dialog.exec()
        dialog.deleteLater()

    def check_compatibility(profile: AccountProfile) -> None:
        """Show which of the account's items cannot be synchronized (D31)."""
        dialog = CompatibilityDialog(profile, parent=window)
        try:
            dialog.check_started(
                sync.check_compatibility(profile.account, dialog.show_result)
            )
        except ApplicationError as error:
            dialog.show_result(CompatibilityFailure(str(error)))
        dialog.exec()
        dialog.deleteLater()

    def offer_deletion_past_limit(status: SyncStatus) -> None:
        """Ask whether a run stopped at the deletion limit may delete anyway,
        and run once past it only if confirmed (D23)."""
        if not status.deletion_limit_exceeded or status.account_id in asked_past_limit:
            return
        asked_past_limit.add(status.account_id)
        try:
            profile = accounts.get(status.account_id)
        except AccountStorageError:
            return
        if profile is None:
            return
        dialog = DeletionPastLimitDialog(
            profile, status.error_message or "", default_backup_root(), parent=window
        )
        accepted = dialog.exec() == DeletionPastLimitDialog.DialogCode.Accepted
        confirmed = dialog.confirmed
        dialog.deleteLater()
        if not (accepted and confirmed):
            return
        try:
            sync.sync_past_deletion_limit(profile.account, confirmed=True)
        except ApplicationError as error:
            QMessageBox.warning(
                window,
                QCoreApplication.translate("MainWindow", "Cannot synchronize"),
                str(error),
            )
            return
        # A continuous account starts again (with the limit) afterwards.
        first_runs.add(profile.id)

    # Confirmed first two-way runs (and runs past the deletion limit) going
    # on, to start continuous ones after.
    first_runs: set[AccountId] = set()

    def start_after_confirmed_first_run(status: SyncStatus) -> None:
        if status.account_id not in first_runs or status.is_active:
            return
        first_runs.discard(status.account_id)
        if (
            status.state is not SyncState.STOPPED
            or status.account_id not in start_after_first_run
        ):
            return
        try:
            profile = accounts.get(status.account_id)
        except AccountStorageError:
            return
        if profile is not None:
            start_sync(profile)

    def attend(profile: AccountProfile) -> None:
        """Ask again what a stopped account needs (its card's button)."""
        status = sync.status(profile.account)
        for asked in (asked_to_sign_in, asked_to_reconcile, asked_past_limit):
            asked.discard(profile.id)
        offer_sign_in(status)
        offer_reconciliation(status)
        offer_deletion_past_limit(status)

    window.attention_requested.connect(attend)

    # Engines report from inside process callbacks: ask from the event loop
    # instead, never from the middle of one.
    status_listeners.append(
        lambda status: QTimer.singleShot(0, lambda: offer_sign_in(status))
    )
    status_listeners.append(
        lambda status: QTimer.singleShot(0, lambda: offer_reconciliation(status))
    )
    status_listeners.append(
        lambda status: QTimer.singleShot(0, lambda: offer_deletion_past_limit(status))
    )
    status_listeners.append(
        lambda status: QTimer.singleShot(
            0, lambda: start_after_confirmed_first_run(status)
        )
    )

    window.account_created.connect(save_account)

    def export_log_file(destination: Path) -> None:
        def write() -> object:
            try:
                export_logs(destination)
            except (OSError, ValueError) as error:
                return str(error)
            return None

        def finished(result: object) -> None:
            if result is None:
                window.statusBar().showMessage(
                    QCoreApplication.translate("MainWindow", "Logs exported."), 5000
                )
            else:
                QMessageBox.warning(
                    window,
                    QCoreApplication.translate("MainWindow", "Logs not exported"),
                    str(result),
                )

        in_thread(write, finished)

    window.export_logs_requested.connect(export_log_file)
    window.account_removal_requested.connect(remove_account)
    window.sync_now_requested.connect(sync_now)
    window.start_sync_requested.connect(start_sync)
    window.stop_sync_requested.connect(stop_sync)
    window.quit_requested.connect(quit_gracefully)

    def terminate(signum: int) -> None:
        """The system asks the application to end: quit as the user would,
        without asking (D36)."""
        name = Signals(signum).name
        if quitting:
            # Hurrying would kill engines inside their grace period, which
            # can leave a two-way run half done; SIGKILL remains for that.
            log.warning("%s received again: already stopping cleanly", name)
            return
        log.info("%s received: quitting", name)
        window.quit_without_asking()
        quit_gracefully()

    termination = TerminationSignals(parent=app)
    termination.received.connect(terminate)
    termination.install()
    window.direction_change_requested.connect(change_direction)
    window.interval_change_requested.connect(change_interval)
    window.deletion_limit_change_requested.connect(change_deletion_limit)
    window.selection_change_requested.connect(change_selection)
    window.google_export_change_requested.connect(change_google_export)
    window.compatibility_check_requested.connect(check_compatibility)
    window.conflicts_requested.connect(show_conflicts)
    window.backups_requested.connect(show_backups)
    window.conflict_policy_change_requested.connect(change_conflict_policy)
    show_open_conflicts()
    window.reauthentication_requested.connect(
        lambda profile: sign_in(profile, renew=True)
    )
    window.show()
    if settings_error is not None:
        QMessageBox.warning(
            window,
            QCoreApplication.translate("MainWindow", "Settings could not be loaded"),
            str(settings_error),
        )
    for profile in list_accounts():
        storage.refresh(profile.account, force_cloud=True)

    # Engines start without a last run; the history knows the one before
    # this start, so the cards need not say "never".
    def read_earlier_syncs() -> object:
        try:
            return SqliteActivityRepository().last_completed()
        except Exception:
            log.exception("Could not read the last synchronizations")
            return {}

    def earlier_syncs_read(result: object) -> None:
        if isinstance(result, dict):
            window.show_earlier_syncs(result)

    in_thread(read_earlier_syncs, earlier_syncs_read)

    if insecure_location is not None:
        QMessageBox.warning(
            window,
            QCoreApplication.translate("MainWindow", "Settings are not private"),
            QCoreApplication.translate(
                "MainWindow",
                "CloudSync GUI could not make its settings private: {error}\n\n"
                "Other users of this computer might be able to read them.",
            ).format(error=insecure_location),
        )

    try:
        accounts.list_all()
    except AccountStorageError as error:
        QMessageBox.warning(
            window,
            QCoreApplication.translate("MainWindow", "Accounts could not be loaded"),
            str(error),
        )

    # Accounts sharing files are refused before every run (D30); say so now
    # rather than at each refused run.
    shared = overlapping_accounts([profile.account for profile in list_accounts()])
    if shared:
        pairs = "\n".join(
            f"'{first.display_name}' ({first.sync_target.local_path}) - "
            f"'{second.display_name}' ({second.sync_target.local_path})"
            for first, second in shared
        )
        QMessageBox.warning(
            window,
            QCoreApplication.translate("MainWindow", "Accounts share files"),
            QCoreApplication.translate(
                "MainWindow",
                "These accounts synchronize folders that share files, so none of "
                "them is synchronized:\n\n{pairs}\n\nTwo accounts must never "
                "synchronize the same files. Remove one of them and add it again "
                "with a folder of its own.",
            ).format(pairs=pairs),
        )

    # Background synchronization starts once the window is up and the event
    # loop runs, so its first status messages have somewhere to appear.
    QTimer.singleShot(0, start_automatically)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
