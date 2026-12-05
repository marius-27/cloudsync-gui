"""The "remove account" use case, with in-memory collaborators."""

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from cloudsync_gui.application.accounts import (
    AccessRevoker,
    AccountDataCleanup,
    AccountDataRemovalError,
    AccountDisconnection,
    AccountStillSyncingError,
    RevocationCallback,
    RevocationResult,
)
from cloudsync_gui.domain.contracts import (
    AccountRepository,
    CredentialAccessDeniedError,
    CredentialStoreUnavailableError,
)
from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    CredentialKey,
    CredentialKind,
    ProviderType,
    Secret,
    SyncState,
    SyncStatus,
)
from tests.fakes import InMemoryCredentialStore

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


class MemoryRepository(AccountRepository):
    def __init__(self, profiles: list[AccountProfile]) -> None:
        self.profiles = {profile.id: profile for profile in profiles}

    def list_all(self) -> list[AccountProfile]:
        return list(self.profiles.values())

    def get(self, account_id: AccountId) -> AccountProfile | None:
        return self.profiles.get(account_id)

    def save(self, profile: AccountProfile) -> None:
        self.profiles[profile.id] = profile

    def remove(self, account_id: AccountId) -> None:
        self.profiles.pop(account_id, None)


class RecordingCleanup(AccountDataCleanup):
    def __init__(self, log: list[str], *, fails: type[Exception] | None = None) -> None:
        self.log, self.fails = log, fails

    def remove_account_data(self, account: CloudAccount) -> None:
        if self.fails is not None:
            raise self.fails("refused")
        self.log.append(f"cleanup {account.id}")


class RecordingRevoker(AccessRevoker):
    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.callbacks: list[RevocationCallback] = []

    def revoke(self, account: CloudAccount, on_finished: RevocationCallback) -> None:
        self.log.append(f"revoke {account.id}")
        self.callbacks.append(on_finished)


@pytest.fixture
def profile(google_account: CloudAccount) -> AccountProfile:
    return AccountProfile(account=google_account, created_at=NOW)


def make(
    profile: AccountProfile,
    log: list[str],
    *,
    state: SyncState = SyncState.STOPPED,
    cleanup_fails: type[Exception] | None = None,
) -> tuple[AccountDisconnection, MemoryRepository, RecordingRevoker]:
    repository = MemoryRepository([profile])
    revoker = RecordingRevoker(log)

    def status_of(account: CloudAccount) -> SyncStatus:
        message = "x" if state is SyncState.ERROR else None
        return SyncStatus(account_id=account.id, state=state, error_message=message)

    disconnection = AccountDisconnection(
        repository=repository,
        status_of=status_of,
        cleanups={
            provider: RecordingCleanup(log, fails=cleanup_fails)
            for provider in ProviderType
        },
        revokers={ProviderType.GOOGLE_DRIVE: revoker},
    )
    return disconnection, repository, revoker


def test_data_is_removed_before_the_profile(profile: AccountProfile) -> None:
    log: list[str] = []
    disconnection, repository, _ = make(profile, log)
    disconnection.disconnect(profile)
    assert log == [f"cleanup {profile.id}"]
    assert repository.list_all() == []


@pytest.mark.parametrize(
    "state", [SyncState.STARTING, SyncState.IDLE, SyncState.SYNCING, SyncState.STOPPING]
)
def test_active_account_is_refused_and_untouched(
    profile: AccountProfile, state: SyncState
) -> None:
    log: list[str] = []
    disconnection, repository, _ = make(profile, log, state=state)
    with pytest.raises(AccountStillSyncingError, match="Stop synchronizing"):
        disconnection.disconnect(profile, revoke_access=True)
    assert log == []
    assert repository.list_all() == [profile]


def test_account_in_error_can_be_removed(profile: AccountProfile) -> None:
    log: list[str] = []
    disconnection, repository, _ = make(profile, log, state=SyncState.ERROR)
    disconnection.disconnect(profile)
    assert repository.list_all() == []


@pytest.mark.parametrize("error", [PermissionError, ValueError])
def test_failed_cleanup_keeps_the_profile(
    profile: AccountProfile, error: type[Exception]
) -> None:
    # ValueError: a store refusing an unusable id must not crash the app.
    log: list[str] = []
    disconnection, repository, _ = make(profile, log, cleanup_fails=error)
    with pytest.raises(AccountDataRemovalError, match="kept; try again"):
        disconnection.disconnect(profile)
    assert repository.list_all() == [profile]


def test_revocation_starts_before_the_token_is_deleted(
    profile: AccountProfile,
) -> None:
    log: list[str] = []
    results: list[RevocationResult] = []
    disconnection, _, revoker = make(profile, log)
    disconnection.disconnect(profile, revoke_access=True, on_revoked=results.append)
    assert log == [f"revoke {profile.id}", f"cleanup {profile.id}"]

    revoker.callbacks[0](RevocationResult(revoked=True, message="done"))
    assert results == [RevocationResult(revoked=True, message="done")]


def test_no_revocation_unless_asked(profile: AccountProfile) -> None:
    log: list[str] = []
    disconnection, _, _ = make(profile, log)
    disconnection.disconnect(profile, revoke_access=False)
    assert not any(entry.startswith("revoke") for entry in log)


def test_services_without_revocation_are_just_cleaned(
    onedrive_account: CloudAccount,
) -> None:
    profile = AccountProfile(account=onedrive_account, created_at=NOW)
    log: list[str] = []
    disconnection, repository, _ = make(profile, log)
    assert not disconnection.can_revoke(ProviderType.ONEDRIVE)
    assert disconnection.can_revoke(ProviderType.GOOGLE_DRIVE)
    disconnection.disconnect(profile, revoke_access=True)
    assert log == [f"cleanup {profile.id}"]
    assert repository.list_all() == []


# --- secrets in the credential store ----------------------------------------


class LockedStore(InMemoryCredentialStore):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    def delete(self, key: CredentialKey) -> None:
        raise self.error


def with_credentials(
    profile: AccountProfile, store: InMemoryCredentialStore
) -> tuple[AccountDisconnection, MemoryRepository]:
    disconnection, repository, _ = make(profile, [])
    return replace(disconnection, credentials=store), repository


def test_secrets_are_deleted_with_the_account(profile: AccountProfile) -> None:
    store = InMemoryCredentialStore()
    mine = CredentialKey(profile.id, CredentialKind.GOOGLE_CLIENT_SECRET)
    other = CredentialKey(AccountId("google_drive-other"), mine.kind)
    store.set(mine, Secret("mine"))
    store.set(other, Secret("other"))
    disconnection, repository = with_credentials(profile, store)
    disconnection.disconnect(profile)
    assert store.get(mine) is None
    assert store.get(other) == Secret("other")
    assert repository.list_all() == []


def test_missing_keyring_does_not_block_removal(profile: AccountProfile) -> None:
    store = LockedStore(CredentialStoreUnavailableError("no Secret Service"))
    disconnection, repository = with_credentials(profile, store)
    disconnection.disconnect(profile)
    assert repository.list_all() == []


def test_locked_keyring_keeps_the_account(profile: AccountProfile) -> None:
    store = LockedStore(CredentialAccessDeniedError("locked"))
    disconnection, repository = with_credentials(profile, store)
    with pytest.raises(AccountDataRemovalError, match="try again"):
        disconnection.disconnect(profile)
    assert repository.list_all() == [profile]
