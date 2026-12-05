"""Choosing how an account's engine settles conflicts by itself (D33)."""

from dataclasses import dataclass

from cloudsync_gui.application.safety import BackUp, no_backup
from cloudsync_gui.domain.contracts import AccountRepository
from cloudsync_gui.domain.models import (
    AccountProfile,
    ConflictPolicy,
    supports_conflict_policy,
)


@dataclass(frozen=True, slots=True, kw_only=True)
class ConflictPolicyChange:
    """Save a new policy, after a settings backup.

    The account may keep running: the next run uses the new policy. No
    policy loses a version, so no confirmation is needed.
    """

    repository: AccountRepository
    back_up: BackUp = no_backup

    def change(self, profile: AccountProfile, policy: ConflictPolicy) -> AccountProfile:
        """Raises:
        ValueError: The account's engine has no such choice.
        """
        if not supports_conflict_policy(profile.provider):
            raise ValueError(
                f"The engine of '{profile.display_name}' decides conflicts itself."
            )
        if policy is profile.account.sync_target.conflict_policy:
            return profile
        updated = profile.with_conflict_policy(policy)
        self.back_up(f"before changing the conflict policy of '{profile.display_name}'")
        self.repository.save(updated)
        return updated
