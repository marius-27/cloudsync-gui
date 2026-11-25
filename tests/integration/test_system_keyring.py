"""The real system keyring. Opt-in: it writes to the user's keyring.

Run with ``CLOUDSYNC_TEST_REAL_KEYRING=1 uv run pytest tests/integration/
test_system_keyring.py``. Entries use the separate service name
``cloudsync-gui-test`` and every test deletes what it wrote, so the
application's real entries are never touched.
"""

import os
from collections.abc import Iterator

import pytest

from cloudsync_gui.domain.contracts import CredentialStore
from cloudsync_gui.infrastructure.credentials import KeyringCredentialStore
from tests.contracts.credential_store import (
    ACCOUNT,
    OTHER,
    CredentialStoreContract,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("CLOUDSYNC_TEST_REAL_KEYRING") != "1",
    reason="writes to the real keyring; set CLOUDSYNC_TEST_REAL_KEYRING=1",
)


class TestSystemKeyring(CredentialStoreContract):
    @pytest.fixture
    def store(self) -> Iterator[CredentialStore]:
        store = KeyringCredentialStore(service="cloudsync-gui-test")
        if not store.is_available():
            pytest.skip("no Secret Service on this system")
        store.delete_account(ACCOUNT)
        store.delete_account(OTHER)
        yield store
        store.delete_account(ACCOUNT)
        store.delete_account(OTHER)
