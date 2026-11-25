"""Removing a Google Drive account's data and revoking its access."""

from collections.abc import Callable

from PySide6.QtCore import QByteArray, QUrl, QUrlQuery
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from cloudsync_gui.application.accounts import (
    AccessRevoker,
    AccountDataCleanup,
    RevocationCallback,
    RevocationResult,
)
from cloudsync_gui.domain.models import CloudAccount
from cloudsync_gui.infrastructure.providers.google_drive.config import (
    RcloneConfigStore,
)

REVOKE_URL = "https://oauth2.googleapis.com/revoke"
"""Google's documented endpoint for revoking an OAuth token."""

MANAGE_ACCESS_URL = "https://myaccount.google.com/permissions"
"""Where the user can check or remove the access by hand."""

REQUEST_TIMEOUT_MS = 15_000

type PostCallback = Callable[[int | None], None]
"""Receives the HTTP status code, or None if Google could not be reached."""

type FormPoster = Callable[[str, dict[str, str], PostCallback], None]


class GoogleDriveAccountCleanup(AccountDataCleanup):
    """Deletes the account's rclone.conf (with its token), cache and state."""

    def __init__(self, config_store: RcloneConfigStore) -> None:
        self._config_store = config_store

    def remove_account_data(self, account: CloudAccount) -> None:
        self._config_store.remove(account.id)


class QtFormPoster:
    """Sends a form with QNetworkAccessManager, without blocking the UI."""

    def __init__(self) -> None:
        self._manager = QNetworkAccessManager()
        self._replies: set[QNetworkReply] = set()

    def __call__(self, url: str, form: dict[str, str], on_done: PostCallback) -> None:
        query = QUrlQuery()
        for key, value in form.items():
            query.addQueryItem(key, value)
        request = QNetworkRequest(QUrl(url))
        request.setHeader(
            QNetworkRequest.KnownHeaders.ContentTypeHeader,
            "application/x-www-form-urlencoded",
        )
        request.setTransferTimeout(REQUEST_TIMEOUT_MS)
        body = QByteArray(
            query.toString(QUrl.ComponentFormattingOption.FullyEncoded).encode()
        )
        reply = self._manager.post(request, body)
        # Kept until finished, or Python could free the reply too early.
        self._replies.add(reply)

        def finished() -> None:
            self._replies.discard(reply)
            status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
            reply.deleteLater()
            on_done(status if isinstance(status, int) else None)

        reply.finished.connect(finished)


class GoogleAccessRevoker(AccessRevoker):
    """Revokes the account's refresh token, which ends the whole grant."""

    def __init__(
        self, config_store: RcloneConfigStore, post: FormPoster | None = None
    ) -> None:
        self._config_store = config_store
        self._post = post
        self._default_post: QtFormPoster | None = None

    def revoke(self, account: CloudAccount, on_finished: RevocationCallback) -> None:
        token = self._config_store.refresh_token(account.id)
        if token is None:
            on_finished(
                RevocationResult(
                    revoked=False,
                    message="There was no Google sign-in to revoke.",
                )
            )
            return

        def done(status: int | None) -> None:
            on_finished(self._result(status))

        self._poster()(REVOKE_URL, {"token": token}, done)

    def _poster(self) -> FormPoster:
        if self._post is not None:
            return self._post
        if self._default_post is None:
            self._default_post = QtFormPoster()
        return self._default_post

    @staticmethod
    def _result(status: int | None) -> RevocationResult:
        if status == 200:
            return RevocationResult(revoked=True, message="Google access was revoked.")
        if status == 400:
            # Google's answer for a token that is no longer valid.
            return RevocationResult(
                revoked=True,
                message="Google access had already ended.",
            )
        return RevocationResult(
            revoked=False,
            message=(
                "Google could not be reached to revoke access. You can remove "
                f"it yourself at {MANAGE_ACCESS_URL}"
            ),
        )
