"""The user's own Google OAuth client (FR-09)."""

from dataclasses import dataclass, field

from cloudsync_gui.domain.errors import DomainValidationError

GOOGLE_CLIENT_ID_SUFFIX = ".apps.googleusercontent.com"
"""Every Google OAuth client ID ends like this."""

MAX_CREDENTIAL_LENGTH = 256


def _check(value: str, name: str) -> None:
    if not value:
        raise DomainValidationError(f"The {name} must not be empty")
    if len(value) > MAX_CREDENTIAL_LENGTH:
        raise DomainValidationError(f"The {name} is too long")
    if any(character.isspace() or not character.isprintable() for character in value):
        raise DomainValidationError(f"The {name} must not contain spaces")


@dataclass(frozen=True, slots=True, kw_only=True)
class OAuthClient:
    """A "Desktop app" OAuth client the user created in Google Cloud.

    With their own client, the user's sign-ins and requests no longer share
    rclone's built-in client, which is rate limited and being retired.

    The secret is kept out of ``repr`` so it never ends up in a log or an
    error message by accident.
    """

    client_id: str
    client_secret: str = field(repr=False)

    def __post_init__(self) -> None:
        _check(self.client_id, "client ID")
        _check(self.client_secret, "client secret")
        if not self.client_id.endswith(GOOGLE_CLIENT_ID_SUFFIX):
            raise DomainValidationError(
                f"A Google client ID ends with {GOOGLE_CLIENT_ID_SUFFIX}"
            )
