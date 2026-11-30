"""The "choose folders" use case (D26)."""

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from cloudsync_gui.application.accounts import AccountStillSyncingError
from cloudsync_gui.application.errors import (
    ConfigurationBackupError,
    InvalidSelectionError,
    SelectionNotSupportedError,
)
from cloudsync_gui.application.selection import SelectionChange
from cloudsync_gui.domain.models import (
    AccountProfile,
    CloudAccount,
    ProviderType,
    SelectiveSync,
    SyncState,
    SyncStatus,
    selection_problem,
    supports_selection,
)
from cloudsync_gui.domain.models import selection as selection_module
from tests.unit.application.test_settings_backups import LoggingRepository

WORK = SelectiveSync.only(["Work"])


def status(state: SyncState) -> Callable[[CloudAccount], SyncStatus]:
    return lambda account: SyncStatus(
        account_id=account.id,
        state=state,
        error_message="x" if state is SyncState.ERROR else None,
    )


def make(
    profile: AccountProfile,
    log: list[str],
    *,
    state: SyncState = SyncState.STOPPED,
    backup_fails: bool = False,
) -> tuple[SelectionChange, LoggingRepository]:
    def back_up(reason: str) -> None:
        if backup_fails:
            raise ConfigurationBackupError("disk full")
        log.append(f"backup: {reason}")

    repository = LoggingRepository(log, profile)
    return (
        SelectionChange(
            repository=repository, status_of=status(state), back_up=back_up
        ),
        repository,
    )


def profile_of(account: CloudAccount) -> AccountProfile:
    return AccountProfile(
        account=account, created_at=datetime(2026, 11, 30, tzinfo=UTC)
    )


def test_saved_after_a_backup(onedrive_account: CloudAccount) -> None:
    log: list[str] = []
    use_case, repository = make(profile_of(onedrive_account), log)
    updated = use_case.change(profile_of(onedrive_account), WORK)
    assert updated.account.sync_target.selection == WORK
    assert repository.get(updated.id) == updated
    assert log == ["backup: before changing the folders of 'Personal'", "save"]


def test_an_unchanged_selection_saves_nothing(onedrive_account: CloudAccount) -> None:
    log: list[str] = []
    use_case, _ = make(profile_of(onedrive_account), log)
    use_case.change(profile_of(onedrive_account), SelectiveSync())
    assert log == []


@pytest.mark.parametrize(
    "state", [SyncState.STARTING, SyncState.IDLE, SyncState.SYNCING]
)
def test_never_while_synchronizing(
    onedrive_account: CloudAccount, state: SyncState
) -> None:
    log: list[str] = []
    use_case, _ = make(profile_of(onedrive_account), log, state=state)
    with pytest.raises(AccountStillSyncingError):
        use_case.change(profile_of(onedrive_account), WORK)
    assert log == []


def test_never_without_a_backup(onedrive_account: CloudAccount) -> None:
    log: list[str] = []
    use_case, repository = make(profile_of(onedrive_account), log, backup_fails=True)
    with pytest.raises(ConfigurationBackupError):
        use_case.change(profile_of(onedrive_account), WORK)
    assert repository.get(onedrive_account.id) == profile_of(onedrive_account)


def test_names_the_service_refuses(onedrive_account: CloudAccount) -> None:
    log: list[str] = []
    use_case, _ = make(profile_of(onedrive_account), log)
    with pytest.raises(InvalidSelectionError, match="does not allow"):
        use_case.change(profile_of(onedrive_account), SelectiveSync.only(["a:b"]))
    assert log == []


def test_engines_without_selections_yet(
    google_account: CloudAccount, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A service whose engine cannot apply one (as Google Drive before D29)."""
    monkeypatch.setattr(
        selection_module, "SELECTIVE_SYNC_PROVIDERS", frozenset({ProviderType.ONEDRIVE})
    )
    log: list[str] = []
    use_case, _ = make(profile_of(google_account), log)
    with pytest.raises(SelectionNotSupportedError):
        use_case.change(profile_of(google_account), WORK)
    # Going back to everything is always possible.
    chosen = profile_of(google_account).with_selection(WORK)
    use_case, _ = make(chosen, log)
    assert use_case.change(chosen, SelectiveSync()).account.sync_target.selection == (
        SelectiveSync()
    )


def test_every_service_supports_selections() -> None:
    assert all(supports_selection(provider) for provider in ProviderType)


@pytest.mark.parametrize(
    ("name", "allowed"),
    [("Work", True), ("Photos [2023]", True), ("a:b", False), ("tail ", False)],
)
def test_onedrive_names(name: str, allowed: bool) -> None:
    problem = selection_problem(ProviderType.ONEDRIVE, SelectiveSync.only([name]))
    assert (problem is None) is allowed
    assert (
        selection_problem(ProviderType.GOOGLE_DRIVE, SelectiveSync.only([name])) is None
    )
