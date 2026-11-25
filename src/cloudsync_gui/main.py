"""Entry point: builds the application and starts the Qt event loop.

This is the composition root: the only place that creates concrete
implementations and connects the layers together.
"""

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from cloudsync_gui.domain.models import AccountProfile, ProviderType
from cloudsync_gui.infrastructure.persistence import (
    AccountStorageError,
    TomlAccountRepository,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.onedrive import (
    REDIRECT_URI,
    OneDriveAuthorization,
    OneDriveConfigStore,
    detect_onedrive_client,
)
from cloudsync_gui.presentation.application import configure_application
from cloudsync_gui.presentation.views import MainWindow


def main() -> int:
    """Run the application and return its exit code."""
    app = QApplication(sys.argv)
    configure_application(app)

    accounts = TomlAccountRepository()
    runner = QtProcessRunner()
    # No engine may outlive the application.
    app.aboutToQuit.connect(lambda: runner.shutdown())
    onedrive_configs = OneDriveConfigStore()

    def list_accounts() -> list[AccountProfile]:
        # An unreadable file was already reported at start-up; offer an empty
        # list instead of crashing, and never overwrite that file.
        try:
            return accounts.list_all()
        except AccountStorageError:
            return []

    window = MainWindow(list_accounts=list_accounts)

    def save_account(profile: AccountProfile) -> None:
        try:
            accounts.save(profile)
        except AccountStorageError as error:
            QMessageBox.critical(window, window.tr("Account not saved"), str(error))
            return
        sign_in(profile)

    def sign_in(profile: AccountProfile) -> None:
        name = profile.display_name
        if profile.provider is not ProviderType.ONEDRIVE:
            window.statusBar().showMessage(
                window.tr(
                    "Account '{name}' added. Signing in to this service "
                    "will be available soon."
                ).format(name=name)
            )
            return

        detection = detect_onedrive_client()
        if detection.executable is None or not detection.info.usable:
            QMessageBox.warning(
                window,
                window.tr("OneDrive client not available"),
                window.tr(
                    "Account '{name}' was added, but it cannot be signed in: "
                    "the OneDrive client is missing or too old."
                ).format(name=name),
            )
            return

        session = OneDriveAuthorization(
            profile.account,
            runner=runner,
            config_store=onedrive_configs,
            executable=detection.executable,
        )
        result = window.sign_in(
            profile, session, response_placeholder=f"{REDIRECT_URI}?code=…"
        )
        message = (
            window.tr("Account '{name}' is signed in.")
            if result.signed_in
            else window.tr("Account '{name}' was added but is not signed in.")
        )
        window.statusBar().showMessage(message.format(name=name))

    window.account_created.connect(save_account)
    window.show()

    try:
        accounts.list_all()
    except AccountStorageError as error:
        QMessageBox.warning(
            window, window.tr("Accounts could not be loaded"), str(error)
        )

    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
