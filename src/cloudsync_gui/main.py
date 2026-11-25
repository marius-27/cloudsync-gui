"""Entry point: builds the application and starts the Qt event loop.

This is the composition root: the only place that creates concrete
implementations and connects the layers together.
"""

import logging
import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from cloudsync_gui.application.accounts import (
    AccountDisconnection,
    AuthorizationSession,
    RevocationResult,
)
from cloudsync_gui.application.errors import ApplicationError
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import AccountProfile, OAuthClient, ProviderType
from cloudsync_gui.infrastructure.credentials import KeyringCredentialStore
from cloudsync_gui.infrastructure.locations import (
    application_directories,
    private_data_roots,
)
from cloudsync_gui.infrastructure.logs import LOGGER_NAME, configure_logging
from cloudsync_gui.infrastructure.permissions import (
    InsecureLocationError,
    enforce_private_trees,
)
from cloudsync_gui.infrastructure.persistence import (
    AccountStorageError,
    TomlAccountRepository,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers import ProviderFactory
from cloudsync_gui.infrastructure.providers.google_drive import (
    GoogleAccessRevoker,
    GoogleDriveAccountCleanup,
    GoogleDriveAuthorization,
    GoogleDriveProvider,
    RcloneConfigStore,
    detect_rclone,
    settings_for,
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
from cloudsync_gui.presentation.application import configure_application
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

    accounts = TomlAccountRepository()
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

    providers = ProviderFactory()
    providers.register(
        ProviderType.ONEDRIVE, lambda: OneDriveProvider(runner, onedrive_configs)
    )
    providers.register(
        ProviderType.GOOGLE_DRIVE,
        lambda: GoogleDriveProvider(runner, rclone_configs),
    )
    sync = SyncService(providers.get)
    disconnection = AccountDisconnection(
        repository=accounts,
        status_of=sync.status,
        cleanups={
            ProviderType.ONEDRIVE: OneDriveAccountCleanup(onedrive_configs),
            ProviderType.GOOGLE_DRIVE: GoogleDriveAccountCleanup(rclone_configs),
        },
        revokers={ProviderType.GOOGLE_DRIVE: GoogleAccessRevoker(rclone_configs)},
        credentials=credentials,
    )

    window = MainWindow(
        list_accounts=list_accounts,
        protected_folders=private_data_roots(),
        can_revoke=disconnection.can_revoke,
        manage_access_urls={ProviderType.ONEDRIVE: MICROSOFT_ACCESS_URL},
    )

    def save_account(profile: AccountProfile, client: OAuthClient | None) -> None:
        try:
            accounts.save(profile)
        except AccountStorageError as error:
            QMessageBox.critical(window, window.tr("Account not saved"), str(error))
            return
        if client is not None:
            # Only in the account's private rclone.conf (0600), never in the
            # accounts file. Written now so a later sign-in still uses it.
            try:
                rclone_configs.write(profile.id, settings_for(profile.account, client))
            except (OSError, ValueError) as error:
                QMessageBox.critical(
                    window, window.tr("Google client not saved"), str(error)
                )
                return
        sign_in(profile)

    def authorization_for(
        profile: AccountProfile,
    ) -> tuple[AuthorizationSession, str] | str:
        """The sign-in session and the placeholder for the pasted address,
        or why the account cannot be signed in."""
        if profile.provider is ProviderType.ONEDRIVE:
            onedrive = detect_onedrive_client()
            if onedrive.executable is None or not onedrive.info.usable:
                return window.tr("the OneDrive client is missing or too old.")
            session: AuthorizationSession = OneDriveAuthorization(
                profile.account,
                runner=runner,
                config_store=onedrive_configs,
                executable=onedrive.executable,
            )
            return session, f"{REDIRECT_URI}?code=…"

        rclone = detect_rclone()
        if rclone.executable is None or not rclone.info.usable:
            return rclone.info.unsupported_reason or window.tr(
                "rclone is missing or too old."
            )
        session = GoogleDriveAuthorization(
            profile.account,
            runner=runner,
            config_store=rclone_configs,
            executable=rclone.executable,
        )
        return session, ""

    def sign_in(profile: AccountProfile) -> None:
        name = profile.display_name
        prepared = authorization_for(profile)
        if isinstance(prepared, str):
            QMessageBox.warning(
                window,
                window.tr("Cannot sign in"),
                window.tr(
                    "Account '{name}' was added, but it cannot be signed in: {reason}"
                ).format(name=name, reason=prepared),
            )
            return

        session, placeholder = prepared
        result = window.sign_in(profile, session, response_placeholder=placeholder)
        message = (
            window.tr("Account '{name}' is signed in.")
            if result.signed_in
            else window.tr("Account '{name}' was added but is not signed in.")
        )
        if (
            result.signed_in
            and profile.provider is ProviderType.GOOGLE_DRIVE
            and not rclone_configs.is_encrypted(profile.id)
        ):
            message += " " + window.tr(
                "No system keyring was found, so its sign-in is stored "
                "unencrypted, readable only by you."
            )
        window.statusBar().showMessage(message.format(name=name))

    def remove_account(profile: AccountProfile, revoke: bool) -> None:
        def revoked(result: RevocationResult) -> None:
            window.statusBar().showMessage(result.message)

        try:
            disconnection.disconnect(profile, revoke_access=revoke, on_revoked=revoked)
        except (ApplicationError, AccountStorageError) as error:
            QMessageBox.warning(window, window.tr("Account not removed"), str(error))
            return
        window.statusBar().showMessage(
            window.tr(
                "Account '{name}' removed. Its files were kept in {folder}."
            ).format(
                name=profile.display_name,
                folder=profile.account.sync_target.local_path,
            )
        )

    window.account_created.connect(save_account)
    window.account_removal_requested.connect(remove_account)
    window.show()

    if insecure_location is not None:
        QMessageBox.warning(
            window,
            window.tr("Settings are not private"),
            window.tr(
                "CloudSync GUI could not make its settings private: {error}\n\n"
                "Other users of this computer might be able to read them."
            ).format(error=insecure_location),
        )

    try:
        accounts.list_all()
    except AccountStorageError as error:
        QMessageBox.warning(
            window, window.tr("Accounts could not be loaded"), str(error)
        )

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
