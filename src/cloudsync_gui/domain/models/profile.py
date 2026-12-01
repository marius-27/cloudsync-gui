"""An account as the user manages it: the account plus what we know about it."""

import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Self

from cloudsync_gui.domain.errors import DomainValidationError
from cloudsync_gui.domain.models.account import AccountId, CloudAccount
from cloudsync_gui.domain.models.conflict_policy import ConflictPolicy
from cloudsync_gui.domain.models.google_export import GoogleExportFormat
from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.domain.models.selection import SelectiveSync
from cloudsync_gui.domain.models.sync_target import SyncDirection

MAX_DISPLAY_NAME_LENGTH = 60


def new_account_id(provider: ProviderType) -> AccountId:
    """A new, unique id such as ``onedrive-3f2a9c1b7d4e``.

    The id names the account's configuration folders, so it only uses
    letters, digits, ``-`` and ``_``, and it never changes after creation:
    renaming an account changes its display name, not its id.
    """
    return AccountId(f"{provider.value}-{uuid.uuid4().hex[:12]}")


@dataclass(frozen=True, slots=True, kw_only=True)
class AccountProfile:
    """One connected cloud account and its application-level settings (FR-01).

    Several profiles may use the same service: each has its own id, folder
    and configuration, so a personal and a work OneDrive never share state.
    """

    account: CloudAccount
    created_at: datetime
    remote_identity: str | None = None
    """Who is signed in, e.g. ``ana@example.com``; known after sign-in."""
    start_automatically: bool = False
    """Whether synchronization starts with the application.

    Off unless the user asks for it (D16): a new account never starts
    copying files merely because the application was opened.
    """

    def __post_init__(self) -> None:
        if self.created_at.tzinfo is None:
            raise DomainValidationError("created_at must be timezone-aware")
        if len(self.account.display_name) > MAX_DISPLAY_NAME_LENGTH:
            raise DomainValidationError(
                f"Display name must be at most {MAX_DISPLAY_NAME_LENGTH} characters"
            )
        if self.remote_identity is not None and not self.remote_identity.strip():
            raise DomainValidationError("remote_identity must not be blank")

    @property
    def id(self) -> AccountId:
        return self.account.id

    @property
    def provider(self) -> ProviderType:
        return self.account.provider

    @property
    def display_name(self) -> str:
        return self.account.display_name

    def renamed(self, display_name: str) -> Self:
        """The same profile under a new name; id and folders stay the same."""
        return replace(
            self, account=replace(self.account, display_name=display_name.strip())
        )

    def with_direction(self, direction: SyncDirection) -> Self:
        """The same profile synchronizing in ``direction``.

        See :func:`direction_change_risks` for what the change implies; it
        must be shown to the user before the change is saved.
        """
        target = replace(self.account.sync_target, direction=direction)
        return replace(self, account=replace(self.account, sync_target=target))

    def with_interval(self, seconds: int) -> Self:
        """The same profile checking the cloud every ``seconds``.

        Raises:
            DomainValidationError: Shorter than the service allows, or
                longer than a day.
        """
        target = replace(self.account.sync_target, interval_seconds=seconds)
        return replace(self, account=replace(self.account, sync_target=target))

    def with_deletion_limit(self, limit: int) -> Self:
        """The same profile stopping runs above ``limit`` deletions.

        Raises:
            DomainValidationError: Outside what the service accepts.
        """
        target = replace(self.account.sync_target, deletion_limit=limit)
        return replace(self, account=replace(self.account, sync_target=target))

    def with_selection(self, selection: SelectiveSync) -> Self:
        """The same profile synchronizing only ``selection``.

        See :func:`needs_full_comparison`: a changed selection needs a
        confirmed full comparison of both sides before regular runs.
        """
        target = replace(self.account.sync_target, selection=selection)
        return replace(self, account=replace(self.account, sync_target=target))

    def with_google_export_format(self, export_format: GoogleExportFormat) -> Self:
        """The same profile with a different Google document export format."""
        target = replace(self.account.sync_target, google_export_format=export_format)
        return replace(self, account=replace(self.account, sync_target=target))

    def with_conflict_policy(self, policy: ConflictPolicy) -> Self:
        """The same profile with a different conflict policy (D33)."""
        target = replace(self.account.sync_target, conflict_policy=policy)
        return replace(self, account=replace(self.account, sync_target=target))

    def signed_in_as(self, identity: str) -> Self:
        """The same profile, now knowing which online account it belongs to."""
        return replace(self, remote_identity=identity.strip())
