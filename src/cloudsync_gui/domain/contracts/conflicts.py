"""Keeping track of synchronization conflicts and acting on decisions (FR-08)."""

from abc import ABC, abstractmethod

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ConflictChoice,
    SyncConflict,
)


class ConflictStore(ABC):
    """Every conflict of an account, open or resolved, between runs (D32)."""

    @abstractmethod
    def load(self, account_id: AccountId) -> list[SyncConflict]:
        """The account's conflicts, oldest first; none if nothing is saved."""

    @abstractmethod
    def save(self, account_id: AccountId, conflicts: list[SyncConflict]) -> None:
        """Replace the account's saved conflicts.

        Raises:
            OSError: They could not be written.
        """


class ConflictResolver(ABC):
    """Carries out a decision on the versions an engine kept (D32)."""

    @abstractmethod
    def supports(self, choice: ConflictChoice) -> bool:
        """Whether this resolver can carry out ``choice`` at all."""

    @abstractmethod
    def can_resolve(self, conflict: SyncConflict, choice: ConflictChoice) -> bool:
        """Whether what is known about the versions is enough for ``choice``."""

    @abstractmethod
    def resolve(
        self, account: CloudAccount, conflict: SyncConflict, choice: ConflictChoice
    ) -> None:
        """Arrange the account's local files as ``choice`` says.

        Nothing is ever deleted: a version left out is moved aside. The
        engine then carries the change to the cloud on its next run.

        Raises:
            OSError: The files are not as reported, or could not be moved;
                what was already done is undone where possible.
        """
