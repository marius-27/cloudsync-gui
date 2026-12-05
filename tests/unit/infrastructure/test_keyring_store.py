"""KeyringCredentialStore against an in-memory keyring backend."""

import pytest
from keyring.backend import KeyringBackend
from keyring.errors import KeyringLocked, PasswordDeleteError

from cloudsync_gui.domain.contracts import (
    CredentialAccessDeniedError,
    CredentialStore,
    CredentialStoreError,
    CredentialStoreUnavailableError,
)
from cloudsync_gui.domain.models import (
    AccountId,
    CredentialKey,
    CredentialKind,
    Secret,
)
from cloudsync_gui.infrastructure.credentials import (
    SERVICE_NAME,
    KeyringCredentialStore,
    secret_service_backend,
)
from tests.contracts.credential_store import CredentialStoreContract

KEY = CredentialKey(AccountId("google_drive-abc"), CredentialKind.GOOGLE_CLIENT_SECRET)


class DictBackend(KeyringBackend):
    """A keyring that forgets everything when the test ends."""

    priority = 1

    def __init__(self) -> None:
        super().__init__()  # type: ignore[no-untyped-call]
        self.items: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self.items.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self.items[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        if self.items.pop((service, username), None) is None:
            raise PasswordDeleteError("not found")


class FailingBackend(DictBackend):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    def get_password(self, service: str, username: str) -> str | None:
        raise self.error


class TestKeyringStoreContract(CredentialStoreContract):
    @pytest.fixture
    def store(self) -> CredentialStore:
        return KeyringCredentialStore(DictBackend)


def test_entries_are_grouped_under_the_application_service() -> None:
    backend = DictBackend()
    store = KeyringCredentialStore(lambda: backend)
    store.set(KEY, Secret("GOCSPX-s"))
    assert backend.items == {
        (SERVICE_NAME, "google_drive-abc/google_client_secret"): "GOCSPX-s"
    }


def test_backend_is_created_once_and_only_when_needed() -> None:
    created: list[DictBackend] = []

    def factory() -> DictBackend:
        created.append(DictBackend())
        return created[-1]

    store = KeyringCredentialStore(factory)
    assert created == []
    store.get(KEY)
    store.set(KEY, Secret("x"))
    assert len(created) == 1


def test_locked_keyring_means_access_denied() -> None:
    store = KeyringCredentialStore(lambda: FailingBackend(KeyringLocked("locked")))
    with pytest.raises(CredentialAccessDeniedError):
        store.get(KEY)


def test_unexpected_errors_are_wrapped_without_the_secret() -> None:
    store = KeyringCredentialStore(
        lambda: FailingBackend(ConnectionError("D-Bus went away"))
    )
    with pytest.raises(CredentialStoreError, match="D-Bus went away") as caught:
        store.get(KEY)
    assert not isinstance(caught.value, CredentialStoreUnavailableError)


def test_missing_service_is_reported_as_unavailable() -> None:
    def no_service() -> KeyringBackend:
        raise CredentialStoreUnavailableError("No Secret Service is available")

    store = KeyringCredentialStore(no_service)
    assert store.is_available() is False
    with pytest.raises(CredentialStoreUnavailableError):
        store.set(KEY, Secret("x"))


def test_empty_value_in_the_keyring_counts_as_missing() -> None:
    backend = DictBackend()
    backend.items[(SERVICE_NAME, KEY.name)] = ""
    assert KeyringCredentialStore(lambda: backend).get(KEY) is None


def test_no_session_bus_means_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nonexistent/bus")
    with pytest.raises(CredentialStoreUnavailableError, match="No Secret Service"):
        secret_service_backend()
    assert KeyringCredentialStore().is_available() is False
