"""Accounts whose folders share files are refused before every run (D30)."""

from collections.abc import Callable
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.application.errors import LocalFolderError
from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    FolderIssue,
    FolderRules,
    ProviderType,
    SyncDirection,
    SyncTarget,
)
from cloudsync_gui.infrastructure.folders import (
    account_folder_problem,
    overlapping_accounts,
)
from tests.fakes import FakeForcingProvider


def make(
    name: str,
    folder: Path,
    provider: ProviderType = ProviderType.GOOGLE_DRIVE,
    direction: SyncDirection = SyncDirection.BIDIRECTIONAL,
) -> CloudAccount:
    return CloudAccount(
        id=AccountId(name.lower()),
        display_name=name,
        provider=provider,
        sync_target=SyncTarget(
            local_path=folder, remote_path=PurePosixPath("/"), direction=direction
        ),
    )


@pytest.fixture
def home(tmp_path: Path) -> Path:
    for folder in ("Drive", "Drive/Work", "OneDrive", "Drive 2"):
        (tmp_path / folder).mkdir()
    (tmp_path / "Alias").symlink_to(tmp_path / "Drive")
    return tmp_path


RULES = FolderRules()  # pytest works in /tmp, which the standard rules refuse


@pytest.mark.parametrize("other_folder", ["Drive", "Drive/Work", "Alias", "Alias/Work"])
def test_a_saved_account_sharing_files_is_refused_even_when_idle(
    home: Path, other_folder: str
) -> None:
    drive = make("Work", home / "Drive")
    other = make("Other", home / other_folder, ProviderType.ONEDRIVE)
    problem = account_folder_problem(drive, [drive, other], RULES)
    assert problem is not None
    assert problem.issue is FolderIssue.SHARED_WITH_ACCOUNT
    assert problem.other_account == "Other"


@pytest.mark.parametrize("direction", list(SyncDirection))
def test_every_direction_is_refused(home: Path, direction: SyncDirection) -> None:
    drive = make("Work", home / "Drive", direction=direction)
    nested = make("Nested", home / "Drive" / "Work")
    assert account_folder_problem(drive, [drive, nested], RULES) is not None


def test_separate_folders_and_the_account_itself_are_fine(home: Path) -> None:
    drive = make("Work", home / "Drive")
    others = [drive, make("A", home / "OneDrive"), make("B", home / "Drive 2")]
    assert account_folder_problem(drive, others, RULES) is None


def test_sharing_is_reported_before_a_missing_folder(home: Path) -> None:
    gone = make("Gone", home / "Missing")
    inside = make("Inside", home / "Missing" / "Sub")
    problem = account_folder_problem(gone, [gone, inside], RULES)
    assert problem is not None and problem.issue is FolderIssue.SHARED_WITH_ACCOUNT


def test_every_pair_sharing_files_is_found(home: Path) -> None:
    drive = make("Work", home / "Drive")
    alias = make("Alias", home / "Alias")
    nested = make("Nested", home / "Drive" / "Work")
    apart = make("Apart", home / "OneDrive")
    pairs = overlapping_accounts([drive, alias, apart, nested])
    names = [(a.display_name, b.display_name) for a, b in pairs]
    assert names == [("Work", "Alias"), ("Work", "Nested"), ("Alias", "Nested")]
    assert overlapping_accounts([drive, apart]) == []


@pytest.mark.parametrize(
    "start",
    [
        lambda service, account: service.sync_now(account),
        lambda service, account: service.start(account),
        lambda service, account: service.reconcile(account, confirmed=True),
        lambda service, account: service.sync_past_deletion_limit(
            account, confirmed=True
        ),
        lambda service, account: service.preview(account, lambda _: None),
    ],
)
def test_no_run_of_any_kind_starts(
    home: Path, start: Callable[[SyncService, CloudAccount], object]
) -> None:
    drive = make("Work", home / "Drive")
    nested = make("Nested", home / "Drive" / "Work")
    provider = FakeForcingProvider(ProviderType.GOOGLE_DRIVE)
    service = SyncService(
        lambda _: provider,
        accounts=lambda: [drive, nested],
        folder_problem=lambda account: (
            None
            if (p := account_folder_problem(account, [drive, nested], RULES)) is None
            else str(p.issue)
        ),
    )
    with pytest.raises(LocalFolderError, match="shared_with_account"):
        start(service, drive)
    assert provider.calls == []


def test_the_drive_check_still_applies(home: Path) -> None:
    """The check before a run keeps every earlier check (stage 12)."""
    unplugged = make("Usb", home / "Drive")
    unplugged = CloudAccount(
        id=unplugged.id,
        display_name=unplugged.display_name,
        provider=unplugged.provider,
        sync_target=SyncTarget(
            local_path=home / "Drive",
            remote_path=PurePosixPath("/"),
            mount_point=Path("/run/media/u/USB"),
        ),
    )
    problem = account_folder_problem(
        unplugged, [unplugged], RULES, find_mount=lambda _: Path("/")
    )
    assert problem is not None and problem.issue is FolderIssue.DRIVE_NOT_MOUNTED
