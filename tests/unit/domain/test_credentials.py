"""Secrets, credential keys and the credential storage contract."""

import logging

import pytest

from cloudsync_gui.domain.contracts import CredentialStore
from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import (
    AccountId,
    CredentialKey,
    CredentialKind,
    Secret,
)
from cloudsync_gui.domain.models.credentials import MAX_SECRET_LENGTH
from tests.contracts.credential_store import CredentialStoreContract
from tests.fakes import InMemoryCredentialStore

VALUE = "GOCSPX-very-secret"


def test_secret_is_hidden_everywhere_it_could_leak(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = Secret(VALUE)
    shown = [
        repr(secret),
        str(secret),
        f"{secret}",
        f"{secret!r}",
        "%s %r" % (secret, secret),  # noqa: UP031 - the old style must be safe too
        "{}".format(secret),  # noqa: UP032
        repr([secret]),
        repr({"client_secret": secret}),
        repr(ValueError(secret)),
    ]
    with caplog.at_level(logging.DEBUG):
        logging.getLogger("test").debug("secret: %s", secret)
        logging.getLogger("test").debug("secret: %r", secret)
    shown.append(caplog.text)
    for text in shown:
        assert VALUE not in text
        assert "***" in text


def test_reveal_gives_the_value() -> None:
    assert Secret(VALUE).reveal() == VALUE


def test_secrets_compare_by_value() -> None:
    assert Secret(VALUE) == Secret(VALUE)
    assert Secret(VALUE) != Secret("other")


@pytest.mark.parametrize("value", ["", "a\0b", "x" * (MAX_SECRET_LENGTH + 1)])
def test_invalid_secrets_are_rejected(value: str) -> None:
    with pytest.raises(DomainValidationError):
        Secret(value)


def test_key_name_is_readable_and_stable() -> None:
    key = CredentialKey(
        AccountId("google_drive-1a2b"), CredentialKind.GOOGLE_CLIENT_SECRET
    )
    assert key.name == "google_drive-1a2b/google_client_secret"


@pytest.mark.parametrize("account_id", ["", "../x", "a/b", "a b"])
def test_key_rejects_unsafe_account_ids(account_id: str) -> None:
    with pytest.raises(DomainValidationError):
        CredentialKey(AccountId(account_id), CredentialKind.GOOGLE_CLIENT_SECRET)


def test_stored_kind_values_never_change() -> None:
    # They name entries in the user's keyring; renaming one loses the secret.
    assert {kind.name: kind.value for kind in CredentialKind} == {
        "GOOGLE_CLIENT_SECRET": "google_client_secret",
        "RCLONE_CONFIG_PASSWORD": "rclone_config_password",
    }


class TestInMemoryCredentialStore(CredentialStoreContract):
    @pytest.fixture
    def store(self) -> CredentialStore:
        return InMemoryCredentialStore()
