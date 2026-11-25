"""Secrets in the desktop's keyring, through the freedesktop Secret Service.

KDE (KWallet 6 / ksecretd), GNOME Keyring and oo7 all provide the Secret
Service D-Bus API, so one backend covers the supported desktops. The
backend is chosen explicitly: ``keyring.get_keyring()`` could otherwise
fall back to a plain-text file keyring, which would defeat the purpose.
"""

from collections.abc import Callable
from contextlib import suppress

from keyring.backend import KeyringBackend
from keyring.backends import SecretService
from keyring.errors import KeyringLocked, PasswordDeleteError

from cloudsync_gui.domain.contracts import (
    CredentialAccessDeniedError,
    CredentialStore,
    CredentialStoreError,
    CredentialStoreUnavailableError,
)
from cloudsync_gui.domain.models import CredentialKey, Secret
from cloudsync_gui.infrastructure.logs import remember_secret

SERVICE_NAME = "cloudsync-gui"
"""Groups every entry of this application in the keyring."""

type BackendFactory = Callable[[], KeyringBackend]


def secret_service_backend() -> KeyringBackend:
    """The Secret Service backend, or an error explaining why it is missing.

    Raises:
        CredentialStoreUnavailableError: No D-Bus session or no provider.
    """
    try:
        # Checks that the session bus and a Secret Service provider exist.
        # Without a bus this raises FileNotFoundError, not a keyring error.
        SecretService.Keyring.priority  # noqa: B018 - evaluated for its check
    except Exception as error:
        raise CredentialStoreUnavailableError(
            f"No Secret Service is available: {error}"
        ) from error
    return SecretService.Keyring()  # type: ignore[no-untyped-call]


class KeyringCredentialStore(CredentialStore):
    """Stores each secret as one Secret Service item.

    The item's user name is the key's name (``<account id>/<kind>``) and its
    service is ``cloudsync-gui``, so the user can find, inspect or delete the
    entries in KWallet Manager or Seahorse.
    """

    def __init__(
        self,
        backend: BackendFactory = secret_service_backend,
        *,
        service: str = SERVICE_NAME,
    ) -> None:
        self._make_backend = backend
        self._backend: KeyringBackend | None = None
        self._service = service

    @property
    def description(self) -> str:
        return "the system keyring (Secret Service)"

    def is_available(self) -> bool:
        """Whether secrets can be stored; never raises."""
        try:
            self._get_backend()
        except CredentialStoreError:
            return False
        return True

    def get(self, key: CredentialKey) -> Secret | None:
        value = self._call(lambda b: b.get_password(self._service, key.name))
        if not value:
            return None
        remember_secret(value)
        return Secret(value)

    def set(self, key: CredentialKey, secret: Secret) -> None:
        remember_secret(secret.reveal())
        self._call(lambda b: b.set_password(self._service, key.name, secret.reveal()))

    def delete(self, key: CredentialKey) -> None:
        def delete(backend: KeyringBackend) -> None:
            # Nothing stored is not an error: deleting is idempotent.
            with suppress(PasswordDeleteError):
                backend.delete_password(self._service, key.name)

        self._call(delete)

    def _get_backend(self) -> KeyringBackend:
        if self._backend is None:
            self._backend = self._make_backend()
        return self._backend

    def _call[T](self, operation: Callable[[KeyringBackend], T]) -> T:
        backend = self._get_backend()
        try:
            return operation(backend)
        except KeyringLocked as error:
            raise CredentialAccessDeniedError(
                "The keyring is locked and was not unlocked."
            ) from error
        except CredentialStoreError:
            raise
        except Exception as error:
            # D-Bus and backend errors come in many types; none may escape
            # as an unexplained crash. Messages never contain the secret.
            raise CredentialStoreError(
                f"The keyring could not be used: {type(error).__name__}: {error}"
            ) from error
