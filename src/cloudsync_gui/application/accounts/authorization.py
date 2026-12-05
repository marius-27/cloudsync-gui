"""Signing an account in to its cloud service, whatever the service.

Each provider has its own login mechanism (OneDrive: a pasted redirect
address; Google Drive: a local web server). The sign-in dialog only knows
this contract, so it works for both without knowing how either is done.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class AuthorizationResult:
    """How a sign-in attempt ended."""

    signed_in: bool
    message: str | None = None
    """Why it failed, in words the user can act on. None on success."""

    @classmethod
    def success(cls) -> AuthorizationResult:
        return cls(signed_in=True)

    @classmethod
    def failure(cls, message: str) -> AuthorizationResult:
        return cls(signed_in=False, message=message)


type UrlCallback = Callable[[str], None]
"""Receives the address of the service's sign-in page."""

type ResultCallback = Callable[[AuthorizationResult], None]
"""Called exactly once per attempt, when it has ended."""


class AuthorizationSession(ABC):
    """One account's sign-in, which may be retried after a failure.

    Credentials are never seen by this application: the user types them on
    the service's own page in the browser, and the sync engine stores the
    resulting token in the account's private configuration directory.
    """

    @property
    @abstractmethod
    def needs_response(self) -> bool:
        """Whether the user must paste the browser's final address back."""

    @property
    @abstractmethod
    def is_active(self) -> bool:
        """Whether an attempt is in progress."""

    @abstractmethod
    def start(self, *, on_url: UrlCallback, on_finished: ResultCallback) -> None:
        """Begin an attempt without blocking.

        ``on_url`` is called once the sign-in page is known. If the account
        is already signed in, ``on_finished`` reports success right away.
        Does nothing while an attempt is already active.
        """

    @abstractmethod
    def submit_response(self, response: str) -> None:
        """Hand the pasted address to the engine to finish signing in.

        Raises:
            ValueError: The text is not the address the service redirects to
                after a sign-in, or the service reported an error in it.
        """

    @abstractmethod
    def cancel(self) -> None:
        """Abandon the attempt. Its ``on_finished`` reports a failure."""
