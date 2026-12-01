"""Telling the interface whenever an account's saved settings change."""

from collections.abc import Callable

from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.models import AccountId, AccountProfile


class ObservedAccountRepository(AccountRepository):
    """Passes every call to ``repository``; reports each successful change.

    Accounts are changed from many places (adding, removing, every setting,
    signing in again); listening here means none of them can be missed.
    """

    def __init__(
        self, repository: AccountRepository, on_changed: Callable[[], None]
    ) -> None:
        self._repository = repository
        self._on_changed = on_changed

    def list_all(self) -> list[AccountProfile]:
        return self._repository.list_all()

    def get(self, account_id: AccountId) -> AccountProfile | None:
        return self._repository.get(account_id)

    def save(self, profile: AccountProfile) -> None:
        self._repository.save(profile)
        self._on_changed()

    def remove(self, account_id: AccountId) -> None:
        self._repository.remove(account_id)
        self._on_changed()
