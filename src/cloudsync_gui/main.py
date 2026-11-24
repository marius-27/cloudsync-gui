"""Entry point: builds the application and starts the Qt event loop.

This is the composition root: the only place that creates concrete
implementations and connects the layers together.
"""

import sys

from PySide6.QtWidgets import QApplication, QMessageBox

from cloudsync_gui.domain.models import AccountProfile
from cloudsync_gui.infrastructure.persistence import (
    AccountStorageError,
    TomlAccountRepository,
)
from cloudsync_gui.presentation.application import configure_application
from cloudsync_gui.presentation.views import MainWindow


def main() -> int:
    """Run the application and return its exit code."""
    app = QApplication(sys.argv)
    configure_application(app)

    accounts = TomlAccountRepository()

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
        window.statusBar().showMessage(
            window.tr(
                "Account '{name}' added. Signing in will be available soon."
            ).format(name=profile.display_name)
        )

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
