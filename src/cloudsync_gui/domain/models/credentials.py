"""Secrets the application keeps for an account, and how they are named."""

from dataclasses import dataclass, field
from enum import StrEnum

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.account import AccountId, is_safe_account_id

MAX_SECRET_LENGTH = 64 * 1024
"""Generous for tokens and passwords, small enough for any secret storage."""

REDACTED = "***"


@dataclass(frozen=True, slots=True)
class Secret:
    """A sensitive value that never shows itself by accident.

    ``repr`` and ``str`` print ``***``, so a secret passed to a log call, an
    error message or a debugger stays hidden. The value is only available
    through :meth:`reveal`, which makes every real use easy to find.
    """

    _value: str = field(repr=False)

    def __post_init__(self) -> None:
        if not self._value:
            raise DomainValidationError("A secret must not be empty")
        if len(self._value) > MAX_SECRET_LENGTH:
            raise DomainValidationError("The secret is too long")
        if "\0" in self._value:
            raise DomainValidationError("A secret must not contain NUL characters")

    def reveal(self) -> str:
        """The actual value. Only for handing it to where it is needed."""
        return self._value

    def __repr__(self) -> str:
        return f"Secret({REDACTED})"

    def __str__(self) -> str:
        return REDACTED


class CredentialKind(StrEnum):
    """What a stored secret is for.

    The values name entries in the system's secret storage, so they must
    never change once released.
    """

    GOOGLE_CLIENT_SECRET = "google_client_secret"
    """The secret of the user's own Google OAuth client (FR-09)."""
    RCLONE_CONFIG_PASSWORD = "rclone_config_password"
    """Encrypts an account's rclone.conf, which holds its Google token."""


@dataclass(frozen=True, slots=True)
class CredentialKey:
    """Which secret: one kind, for one account."""

    account_id: AccountId
    kind: CredentialKind

    def __post_init__(self) -> None:
        if not is_safe_account_id(self.account_id):
            raise DomainValidationError(
                "Account id may only contain letters, digits, '-' and '_'"
            )

    @property
    def name(self) -> str:
        """A stable, readable entry name, e.g. ``google_drive-1a2b/…``."""
        return f"{self.account_id}/{self.kind.value}"
