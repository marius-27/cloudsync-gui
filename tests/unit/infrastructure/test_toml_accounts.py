"""Account profiles in accounts.toml."""

import tomllib
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    ProviderType,
    SelectiveSync,
    SyncDirection,
    SyncTarget,
)
from cloudsync_gui.infrastructure.persistence import (
    AccountStorageError,
    TomlAccountRepository,
)
from cloudsync_gui.infrastructure.persistence.toml_accounts import (
    ACCOUNTS_FILE_VERSION,
    default_accounts_file,
)

NOW = datetime(2026, 11, 25, 12, 30, 15, 123456, tzinfo=UTC)


def make_profile(
    account_id: str = "onedrive-aaaaaaaaaaaa",
    name: str = "Personal",
    provider: ProviderType = ProviderType.ONEDRIVE,
    **changes: object,
) -> AccountProfile:
    account = CloudAccount(
        id=AccountId(account_id),
        display_name=name,
        provider=provider,
        sync_target=SyncTarget(
            local_path=Path(f"/home/u/{name}"),
            remote_path=PurePosixPath("/"),
            direction=SyncDirection.DOWNLOAD_ONLY,
        ),
    )
    return AccountProfile(account=account, created_at=NOW, **changes)  # type: ignore[arg-type]


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "cloudsync-gui" / "accounts.toml"


def reopen(path: Path) -> TomlAccountRepository:
    """A new repository, as after restarting the application."""
    return TomlAccountRepository(path)


def test_missing_file_means_no_accounts(path: Path) -> None:
    assert TomlAccountRepository(path).list_all() == []
    assert not path.exists()


def test_every_field_survives_a_restart(path: Path) -> None:
    profile = make_profile(
        name="Ăla cu diacritice",
        remote_identity="ana@example.com",
        start_automatically=False,
    )
    TomlAccountRepository(path).save(profile)
    assert reopen(path).list_all() == [profile]


def test_time_zone_of_created_at_is_kept(path: Path) -> None:
    local = datetime(2026, 11, 25, 14, 0, tzinfo=timezone(timedelta(hours=2)))
    profile = make_profile()
    profile = AccountProfile(account=profile.account, created_at=local)
    TomlAccountRepository(path).save(profile)
    assert reopen(path).list_all()[0].created_at == local


def test_order_of_addition_is_kept(path: Path) -> None:
    repository = TomlAccountRepository(path)
    names = ["Zeta", "Alpha", "Mid"]
    for number, name in enumerate(names):
        repository.save(make_profile(f"onedrive-{number:012d}", name))
    assert [p.display_name for p in reopen(path).list_all()] == names


def test_saving_again_replaces_in_place(path: Path) -> None:
    repository = TomlAccountRepository(path)
    first = make_profile("onedrive-000000000001", "One")
    second = make_profile("onedrive-000000000002", "Two")
    repository.save(first)
    repository.save(second)
    repository.save(first.renamed("Uno"))
    assert [p.display_name for p in reopen(path).list_all()] == ["Uno", "Two"]
    assert reopen(path).get(first.id) == first.renamed("Uno")


def test_remove_and_get(path: Path) -> None:
    repository = TomlAccountRepository(path)
    profile = make_profile()
    repository.save(profile)
    repository.remove(AccountId("onedrive-doesnotexist"))
    assert repository.get(profile.id) == profile
    repository.remove(profile.id)
    assert repository.get(profile.id) is None
    assert reopen(path).list_all() == []


def test_file_is_private_and_versioned(path: Path) -> None:
    TomlAccountRepository(path).save(make_profile())
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700
    assert tomllib.loads(path.read_text())["version"] == ACCOUNTS_FILE_VERSION
    assert not any(p.name.endswith(".tmp") for p in path.parent.iterdir())


def test_no_secret_is_ever_written(path: Path) -> None:
    TomlAccountRepository(path).save(make_profile(remote_identity="ana@example.com"))
    text = path.read_text().lower()
    for word in ("token", "secret", "password", "client_id"):
        assert word not in text


@pytest.mark.parametrize(
    ("content", "words"),
    [
        ("this is [not toml", "Cannot read"),
        ("version = 99\n", "version 99"),
        ("accounts = []\n", "version None"),
        ("version = 1\naccounts = 5\n", "must be a list"),
        ("version = 1\naccounts = [1]\n", "must be a table"),
    ],
)
def test_unreadable_files_are_reported_and_left_unchanged(
    path: Path, content: str, words: str
) -> None:
    path.parent.mkdir(parents=True)
    path.write_text(content)
    repository = TomlAccountRepository(path)
    with pytest.raises(AccountStorageError, match=words):
        repository.list_all()
    with pytest.raises(AccountStorageError):
        repository.save(make_profile())
    assert path.read_text() == content


def valid_record(**changes: object) -> str:
    record = {
        "id": '"onedrive-aaaaaaaaaaaa"',
        "display_name": '"Personal"',
        "provider": '"onedrive"',
        "local_path": '"/home/u/OneDrive"',
        "remote_path": '"/"',
        "direction": '"bidirectional"',
        "created_at": "2026-11-25T12:00:00Z",
    }
    record.update({key: str(value) for key, value in changes.items()})
    lines = "\n".join(f"{key} = {value}" for key, value in record.items())
    return f"version = 1\n\n[[accounts]]\n{lines}\n"


def test_hand_written_record_is_read(path: Path) -> None:
    path.parent.mkdir(parents=True)
    path.write_text(valid_record())
    (profile,) = TomlAccountRepository(path).list_all()
    assert profile.start_automatically is False  # missing: the safe default
    assert profile.account.sync_target.mount_point is None  # not recorded then
    assert profile.created_at == datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    "changes",
    [
        {"id": '"../../.ssh"'},
        {"id": '"a/b"'},
        {"provider": '"dropbox"'},
        {"direction": '"sideways"'},
        {"local_path": '"relative/path"'},
        {"remote_path": '"Documents"'},
        {"display_name": '""'},
        {"display_name": "42"},
        {"created_at": "2026-11-25T12:00:00"},
        {"created_at": '"yesterday"'},
        {"start_automatically": '"yes"'},
        {"remote_identity": "7"},
        {"mount_point": "5"},
        {"deletion_limit": '"many"'},
        {"deletion_limit": "true"},
        {"deletion_limit": "0"},
        {"mount_point": '"relative/mount"'},
        {"selection": '"Work"'},
        {"selection": '{ mode = "some" }'},
        {"selection": '{ included = ["Work"] }'},
        {"selection": '{ mode = "only", included = [] }'},
        {"selection": '{ mode = "only", included = "Work" }'},
        {"selection": '{ mode = "only", included = [5] }'},
        {"selection": '{ mode = "only", included = ["../.ssh"] }'},
        {"selection": '{ mode = "only", included = ["Work"], excluded = ["Music"] }'},
    ],
)
def test_invalid_values_are_rejected_by_the_domain(
    path: Path, changes: dict[str, object]
) -> None:
    path.parent.mkdir(parents=True)
    content = valid_record(**changes)
    path.write_text(content)
    with pytest.raises(AccountStorageError, match="Invalid account"):
        TomlAccountRepository(path).list_all()
    assert path.read_text() == content


def test_duplicate_ids_are_rejected(path: Path) -> None:
    path.parent.mkdir(parents=True)
    record = valid_record()
    path.write_text(record + record.split("\n", 2)[2])
    with pytest.raises(AccountStorageError, match="duplicate"):
        TomlAccountRepository(path).list_all()


def test_failed_save_keeps_the_previous_state(path: Path) -> None:
    repository = TomlAccountRepository(path)
    first = make_profile()
    repository.save(first)
    # Something the application cannot replace sits where the temporary
    # file must go.
    blocker = path.with_name(f".{path.name}.tmp")
    blocker.mkdir()
    (blocker / "keep").write_text("x")
    with pytest.raises(AccountStorageError, match="Cannot save"):
        repository.save(make_profile("onedrive-bbbbbbbbbbbb", "Second"))
    assert repository.list_all() == [first]
    assert reopen(path).list_all() == [first]


def test_default_location_follows_xdg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert default_accounts_file() == tmp_path / "cloudsync-gui" / "accounts.toml"
    monkeypatch.setenv("XDG_CONFIG_HOME", "relative")
    assert (
        default_accounts_file() == Path.home() / ".config/cloudsync-gui/accounts.toml"
    )


def test_the_drive_the_folder_is_on_is_remembered(path: Path) -> None:
    profile = make_profile()
    target = replace(profile.account.sync_target, mount_point=Path("/run/media/u/USB"))
    profile = replace(profile, account=replace(profile.account, sync_target=target))
    TomlAccountRepository(path).save(profile)
    (loaded,) = TomlAccountRepository(path).list_all()
    assert loaded.account.sync_target.mount_point == Path("/run/media/u/USB")
    # Kept when other settings change.
    assert loaded.with_interval(3600).account.sync_target.mount_point == Path(
        "/run/media/u/USB"
    )
    assert loaded.with_direction(
        SyncDirection.UPLOAD_ONLY
    ).account.sync_target.mount_point == Path("/run/media/u/USB")


@pytest.mark.parametrize(
    "selection",
    [
        SelectiveSync.only(["Work", "Photos/2024"], ["Work/Old"]),
        SelectiveSync.everything_except("Videos", "Photos [2023]"),
    ],
)
def test_the_selection_survives_a_restart(path: Path, selection: SelectiveSync) -> None:
    profile = make_profile().with_selection(selection)
    TomlAccountRepository(path).save(profile)
    (loaded,) = reopen(path).list_all()
    assert loaded.account.sync_target.selection == selection
    # Kept when other settings change.
    assert loaded.with_interval(3600).account.sync_target.selection == selection
    assert (
        loaded.with_direction(SyncDirection.UPLOAD_ONLY).account.sync_target.selection
        == selection
    )


def test_everything_writes_no_selection(path: Path) -> None:
    """Files stay as they were for accounts that synchronize everything."""
    TomlAccountRepository(path).save(make_profile())
    assert "selection" not in path.read_text()
    (loaded,) = reopen(path).list_all()
    assert loaded.account.sync_target.selection.is_everything


def test_the_selection_is_readable_by_hand(path: Path) -> None:
    profile = make_profile().with_selection(SelectiveSync.only(["Work"], ["Work/Old"]))
    TomlAccountRepository(path).save(profile)
    (record,) = tomllib.loads(path.read_text())["accounts"]
    assert record["selection"] == {
        "mode": "only",
        "included": ["Work"],
        "excluded": ["Work/Old"],
    }


def test_google_export_format_survives_restart(path: Path) -> None:
    from cloudsync_gui.domain.models import GoogleExportFormat

    profile = make_profile(
        provider=ProviderType.GOOGLE_DRIVE
    ).with_google_export_format(GoogleExportFormat.OPEN_DOCUMENT)
    TomlAccountRepository(path).save(profile)
    assert reopen(path).get(profile.id) == profile
    assert 'google_export_format = "open_document"' in path.read_text()
