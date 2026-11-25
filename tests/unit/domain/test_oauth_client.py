"""The user's own Google OAuth client."""

import pytest

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models import OAuthClient

CLIENT_ID = "123-abc.apps.googleusercontent.com"


def test_valid_client() -> None:
    client = OAuthClient(client_id=CLIENT_ID, client_secret="GOCSPX-secret")
    assert client.client_id == CLIENT_ID


def test_secret_never_appears_in_repr() -> None:
    client = OAuthClient(client_id=CLIENT_ID, client_secret="GOCSPX-secret")
    assert "GOCSPX-secret" not in repr(client)
    assert CLIENT_ID in repr(client)


@pytest.mark.parametrize(
    ("client_id", "client_secret"),
    [
        ("", "s"),
        (CLIENT_ID, ""),
        ("123-abc", "s"),
        ("GOCSPX-secret", CLIENT_ID),
        (f"1 2{CLIENT_ID}", "s"),
        (CLIENT_ID, "a b"),
        (CLIENT_ID, "a\nb"),
        (CLIENT_ID, "x" * 300),
    ],
)
def test_invalid_clients_are_rejected(client_id: str, client_secret: str) -> None:
    with pytest.raises(DomainValidationError):
        OAuthClient(client_id=client_id, client_secret=client_secret)
