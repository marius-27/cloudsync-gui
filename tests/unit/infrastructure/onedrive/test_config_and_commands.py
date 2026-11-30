"""Per-account configuration files and client command lines."""

import stat
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SyncDirection,
    SyncTarget,
)
from cloudsync_gui.infrastructure.providers.onedrive import (
    FORBIDDEN_OPTIONS,
    OneDriveCommandBuilder,
    OneDriveConfig,
    OneDriveConfigStore,
    default_config_root,
    parse_config,
)

SYNC_DIR = Path("/home/user/OneDrive Personal")


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class TestOneDriveConfig:
    def test_renders_client_format(self) -> None:
        text = OneDriveConfig(sync_dir=SYNC_DIR).render()
        assert text.startswith("# Written by CloudSync GUI")
        assert parse_config(text) == {
            "sync_dir": str(SYNC_DIR),
            "monitor_interval": "300",
            "monitor_log_frequency": "1",
            "classify_as_big_delete": "1000",
            "bypass_data_preservation": "false",
            "use_recycle_bin": "true",
        }

    def test_download_only_never_cleans_up_local_files(self) -> None:
        values = parse_config(
            OneDriveConfig(
                sync_dir=SYNC_DIR, direction=SyncDirection.DOWNLOAD_ONLY
            ).render()
        )
        assert values["download_only"] == "true"
        assert "cleanup_local_files" not in values

    def test_upload_only_keeps_remote_files(self) -> None:
        values = parse_config(
            OneDriveConfig(
                sync_dir=SYNC_DIR, direction=SyncDirection.UPLOAD_ONLY
            ).render()
        )
        assert values["upload_only"] == "true"
        assert values["no_remote_delete"] == "true"

    @pytest.mark.parametrize(
        "options",
        [
            {"sync_dir": Path("relative")},
            {"sync_dir": Path('/home/a"b')},
            {"sync_dir": Path("/home/a\nb")},
            {"sync_dir": SYNC_DIR, "monitor_interval": 60},
            {"sync_dir": SYNC_DIR, "classify_as_big_delete": 0},
        ],
    )
    def test_rejects_unsafe_values(self, options: dict[str, object]) -> None:
        with pytest.raises(ValueError):
            OneDriveConfig(**options)  # type: ignore[arg-type]

    def test_for_account_rejects_remote_subfolder(
        self, onedrive_account: CloudAccount
    ) -> None:
        account = CloudAccount(
            id=onedrive_account.id,
            display_name="Docs",
            provider=ProviderType.ONEDRIVE,
            sync_target=SyncTarget(
                local_path=SYNC_DIR, remote_path=PurePosixPath("/Documents")
            ),
        )
        with pytest.raises(ValueError, match="sub-folder"):
            OneDriveConfig.for_account(account)


class TestConfigStore:
    @pytest.fixture
    def store(self, tmp_path: Path) -> OneDriveConfigStore:
        return OneDriveConfigStore(tmp_path / "onedrive")

    def test_writes_private_config(self, store: OneDriveConfigStore) -> None:
        result = store.write(AccountId("personal"), OneDriveConfig(sync_dir=SYNC_DIR))

        config_file = result.config_dir / "config"
        assert mode(result.config_dir) == 0o700
        assert mode(config_file) == 0o600
        assert parse_config(config_file.read_text())["sync_dir"] == str(SYNC_DIR)
        assert [p.name for p in result.config_dir.iterdir()] == ["config"]

    def test_resync_needed_only_after_sync_dir_change_post_sync(
        self, store: OneDriveConfigStore
    ) -> None:
        account = AccountId("personal")
        store.write(account, OneDriveConfig(sync_dir=SYNC_DIR))
        moved = OneDriveConfig(sync_dir=Path("/home/user/Elsewhere"))

        assert not store.write(account, moved).resync_required  # never synced
        (store.config_dir(account) / "items.sqlite3").touch()
        assert not store.write(account, moved).resync_required  # unchanged
        assert store.write(account, OneDriveConfig(sync_dir=SYNC_DIR)).resync_required

    @pytest.mark.parametrize("account_id", ["../escape", "a/b", "", "with space"])
    def test_rejects_unsafe_account_ids(
        self, store: OneDriveConfigStore, account_id: str
    ) -> None:
        with pytest.raises(ValueError):
            store.config_dir(AccountId(account_id))

    def test_default_root_follows_xdg(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
        assert default_config_root() == tmp_path / "cloudsync-gui" / "onedrive"

    def test_default_root_is_never_the_clients_own(self) -> None:
        assert default_config_root() != Path.home() / ".config" / "onedrive"


class TestCommandBuilder:
    CONFDIR = Path("/home/user/.config/cloudsync-gui/onedrive/personal")

    @pytest.fixture
    def builder(self) -> OneDriveCommandBuilder:
        return OneDriveCommandBuilder(Path("/usr/bin/onedrive"))

    @pytest.mark.parametrize(
        ("build", "expected"),
        [
            (lambda b, d: b.sync_once(d), ["--sync", "--verbose"]),
            (
                lambda b, d: b.sync_once(d, dry_run=True),
                ["--sync", "--verbose", "--dry-run"],
            ),
            (
                lambda b, d: b.monitor(d),
                ["--monitor", "--verbose", "--disable-notifications"],
            ),
            (lambda b, d: b.sync_status(d), ["--display-sync-status"]),
            (lambda b, d: b.display_config(d), ["--display-config"]),
        ],
    )
    def test_commands(
        self, builder: OneDriveCommandBuilder, build: object, expected: list[str]
    ) -> None:
        spec = build(builder, self.CONFDIR)  # type: ignore[operator]
        assert spec.program == Path("/usr/bin/onedrive")
        assert list(spec.arguments) == ["--confdir", str(self.CONFDIR), *expected]
        assert not FORBIDDEN_OPTIONS.intersection(spec.arguments)

    def test_rejects_relative_paths(self, builder: OneDriveCommandBuilder) -> None:
        with pytest.raises(ValueError):
            OneDriveCommandBuilder(Path("onedrive"))
        with pytest.raises(ValueError):
            builder.monitor(Path("relative"))
