"""What every CredentialStore must do, whatever keeps the secrets.

Subclass :class:`CredentialStoreContract` with a ``store`` fixture to run
these tests against an implementation; the in-memory fake uses it now and
the system keyring will use it too.
"""

import pytest

from cloudsync_gui.domain.contracts import CredentialStore
from cloudsync_gui.domain.models import (
    AccountId,
    CredentialKey,
    CredentialKind,
    Secret,
)

ACCOUNT = AccountId("google_drive-contract01")
OTHER = AccountId("google_drive-contract02")
CLIENT_SECRET = CredentialKey(ACCOUNT, CredentialKind.GOOGLE_CLIENT_SECRET)
CONFIG_PASSWORD = CredentialKey(ACCOUNT, CredentialKind.RCLONE_CONFIG_PASSWORD)
OTHER_SECRET = CredentialKey(OTHER, CredentialKind.GOOGLE_CLIENT_SECRET)


class CredentialStoreContract:
    """Not collected by itself (no ``Test`` prefix); subclass it."""

    @pytest.fixture
    def store(self) -> CredentialStore:
        raise NotImplementedError

    def test_has_a_description_for_the_user(self, store: CredentialStore) -> None:
        assert store.description.strip()

    def test_missing_secret_is_none(self, store: CredentialStore) -> None:
        assert store.get(CLIENT_SECRET) is None

    def test_secret_comes_back_unchanged(self, store: CredentialStore) -> None:
        value = "GOCSPX-ăîșț %s {0} \\n 'quoted' " + "x" * 2000
        store.set(CLIENT_SECRET, Secret(value))
        secret = store.get(CLIENT_SECRET)
        assert secret is not None
        assert secret.reveal() == value

    def test_set_replaces(self, store: CredentialStore) -> None:
        store.set(CLIENT_SECRET, Secret("first"))
        store.set(CLIENT_SECRET, Secret("second"))
        assert store.get(CLIENT_SECRET) == Secret("second")

    def test_keys_are_independent(self, store: CredentialStore) -> None:
        store.set(CLIENT_SECRET, Secret("client"))
        store.set(CONFIG_PASSWORD, Secret("password"))
        store.set(OTHER_SECRET, Secret("other"))
        assert store.get(CLIENT_SECRET) == Secret("client")
        assert store.get(CONFIG_PASSWORD) == Secret("password")
        assert store.get(OTHER_SECRET) == Secret("other")

    def test_delete_is_idempotent(self, store: CredentialStore) -> None:
        store.set(CLIENT_SECRET, Secret("client"))
        store.delete(CLIENT_SECRET)
        store.delete(CLIENT_SECRET)
        assert store.get(CLIENT_SECRET) is None

    def test_delete_account_only_touches_that_account(
        self, store: CredentialStore
    ) -> None:
        store.set(CLIENT_SECRET, Secret("client"))
        store.set(CONFIG_PASSWORD, Secret("password"))
        store.set(OTHER_SECRET, Secret("other"))
        store.delete_account(ACCOUNT)
        assert store.get(CLIENT_SECRET) is None
        assert store.get(CONFIG_PASSWORD) is None
        assert store.get(OTHER_SECRET) == Secret("other")
        store.delete_account(ACCOUNT)
