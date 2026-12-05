"""Walks the user through signing an account in to its cloud service."""

from collections.abc import Callable

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cloudsync_gui.application.accounts import (
    AuthorizationResult,
    AuthorizationSession,
)

type UrlOpener = Callable[[str], bool]


def open_in_browser(url: str) -> bool:
    """Open ``url`` in the user's default browser."""
    return QDesktopServices.openUrl(QUrl(url))


class SignInDialog(QDialog):
    """Opens the service's sign-in page and collects the redirect address.

    The dialog never sees a password: the user signs in on the service's
    own page. It is accepted only once the session reports success.
    """

    def __init__(
        self,
        session: AuthorizationSession,
        *,
        account_name: str,
        service_name: str,
        response_placeholder: str = "",
        open_url: UrlOpener = open_in_browser,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._session = session
        self._open_url = open_url
        self._url: str | None = None
        self._result: AuthorizationResult | None = None
        self._closed = False

        self.setWindowTitle(
            self.tr("Sign in to {service}").format(service=service_name)
        )
        self.setMinimumWidth(520)

        intro = QLabel(
            self.tr(
                "Sign in to <b>{service}</b> for the account <b>{name}</b>. "
                "Your password is entered on the {service} page only; "
                "CloudSync GUI never sees it."
            ).format(service=service_name, name=account_name)
        )
        intro.setWordWrap(True)

        step_one = QLabel(self.tr("1. Open the sign-in page and sign in."))
        self._open_button = QPushButton(self.tr("Open Sign-in Page"))
        self._copy_button = QPushButton(self.tr("Copy Link"))
        self._open_button.clicked.connect(self._open_sign_in_page)
        self._copy_button.clicked.connect(self._copy_link)
        buttons_row = QHBoxLayout()
        buttons_row.addWidget(self._open_button)
        buttons_row.addWidget(self._copy_button)
        buttons_row.addStretch()

        self._step_two = QLabel(
            self.tr(
                "2. After signing in, the browser shows an empty page. Copy the "
                "full address from its address bar and paste it here:"
            )
        )
        self._step_two.setWordWrap(True)
        self._response = QLineEdit()
        self._response.setPlaceholderText(response_placeholder)
        self._response.textChanged.connect(self._update_buttons)
        self._response.returnPressed.connect(self._submit)

        self._status = QLabel()
        self._status.setWordWrap(True)
        self._error = QLabel()
        self._error.setObjectName("accountError")
        self._error.setWordWrap(True)
        self._error.hide()

        self._buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self._finish_button = self._buttons.addButton(
            self.tr("Finish Sign-in"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self._retry_button = self._buttons.addButton(
            self.tr("Try Again"), QDialogButtonBox.ButtonRole.ActionRole
        )
        self._finish_button.clicked.connect(self._submit)
        self._retry_button.clicked.connect(self._begin)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addSpacing(8)
        layout.addWidget(step_one)
        layout.addLayout(buttons_row)
        if session.needs_response:
            layout.addWidget(self._step_two)
            layout.addWidget(self._response)
        else:
            self._step_two.setText(
                self.tr(
                    "2. Allow access. This window continues by itself once "
                    "you are done in the browser."
                )
            )
            layout.addWidget(self._step_two)
            self._response.hide()
            self._finish_button.hide()
        layout.addWidget(self._status)
        layout.addWidget(self._error)
        layout.addStretch()
        layout.addWidget(self._buttons)

        # Started from the dialog's own event loop: a session that finishes
        # at once (already signed in) can then close the dialog normally.
        QTimer.singleShot(0, self._begin)

    @property
    def result_of_sign_in(self) -> AuthorizationResult | None:
        """How the last attempt ended, or None while it is running."""
        return self._result

    @property
    def sign_in_url(self) -> str | None:
        return self._url

    def reject(self) -> None:
        """Cancel closes the dialog at once; the engine is stopped behind it."""
        self._session.cancel()
        super().reject()

    def done(self, result: int) -> None:
        # The session may still report back after the dialog has closed
        # (a cancelled engine ends a moment later); that report is ignored.
        self._closed = True
        super().done(result)

    def _begin(self) -> None:
        if self._closed:
            return
        self._url, self._result = None, None
        self._response.clear()
        self._error.hide()
        self._status.setText(self.tr("Preparing the sign-in…"))
        self._update_buttons()
        self._session.start(on_url=self._url_ready, on_finished=self._finished)

    def _url_ready(self, url: str) -> None:
        if self._closed:
            return
        self._url = url
        self._status.setText(self.tr("Waiting for you to sign in…"))
        self._update_buttons()

    def _open_sign_in_page(self) -> None:
        if self._url is not None and not self._open_url(self._url):
            self._show_error(
                self.tr(
                    "The browser could not be opened. Use Copy Link and paste "
                    "the address into your browser."
                )
            )

    def _copy_link(self) -> None:
        if self._url is not None:
            QGuiApplication.clipboard().setText(self._url)
            self._status.setText(self.tr("Link copied."))

    def _submit(self) -> None:
        if not self._finish_button.isEnabled():
            return
        try:
            self._session.submit_response(self._response.text())
        except (OSError, ValueError) as error:
            self._show_error(str(error))
            return
        self._error.hide()
        self._status.setText(self.tr("Checking the sign-in…"))
        self._response.setEnabled(False)
        self._update_buttons()

    def _finished(self, result: AuthorizationResult) -> None:
        if self._closed:
            return
        self._result = result
        self._response.setEnabled(True)
        if result.signed_in:
            self._status.setText(self.tr("Signed in."))
            self.accept()
            return
        self._status.setText(self.tr("Not signed in."))
        self._show_error(result.message or self.tr("Signing in did not complete."))
        self._update_buttons()

    def _show_error(self, message: str) -> None:
        self._error.setText(message)
        self._error.show()

    def _update_buttons(self) -> None:
        waiting = self._url is not None and self._session.is_active
        self._open_button.setEnabled(waiting)
        self._copy_button.setEnabled(waiting)
        self._finish_button.setEnabled(
            waiting
            and self._response.isEnabled()
            and bool(self._response.text().strip())
        )
        failed = self._result is not None and not self._result.signed_in
        self._retry_button.setVisible(failed)
