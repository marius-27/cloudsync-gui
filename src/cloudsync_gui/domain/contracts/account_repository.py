"""Where account profiles are kept between runs (Repository Pattern)."""

from abc import ABC, abstractmethod

from cloudsync_gui.domain.models import AccountId, AccountProfile


class AccountRepository(ABC):
    """Stores and retrieves account profiles.

    The rest of the application only knows this interface, not the file
    format, so the storage can change (TOML file, SQLite) without touching
    the code that manages accounts, and tests can use an in-memory version.
    """

    @abstractmethod
    def list_all(self) -> list[AccountProfile]:
        """Every saved profile, in the order they were added."""

    @abstractmethod
    def get(self, account_id: AccountId) -> AccountProfile | None:
        """The profile with ``account_id``, or None if there is none."""

    @abstractmethod
    def save(self, profile: AccountProfile) -> None:
        """Add ``profile``, or replace the saved profile with the same id."""

    @abstractmethod
    def remove(self, account_id: AccountId) -> None:
        """Forget the profile. Does nothing if it does not exist.

        This only removes the application's record: it never deletes any
        file, locally or online.
        """
