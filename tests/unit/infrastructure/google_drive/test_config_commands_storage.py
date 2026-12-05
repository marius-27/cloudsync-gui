"""rclone configuration files, command lines and storage output."""

import stat
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import AccountId, OAuthClient
from cloudsync_gui.infrastructure.providers.google_drive import (
    FORBIDDEN_OPTIONS,
    FORBIDDEN_SUBCOMMANDS,
    DriveScope,
    DriveSettings,
    GoogleDriveCommandBuilder,
    RcloneAccountFiles,
    RcloneConfigStore,
    default_config_root,
    default_state_root,
    parse_about_json,
    remote_spec,
)

TOKEN = '{"access_token":"ya29.a%2Fb","refresh_token":"1//x"}'
CLIENT_ID = "123-abc.apps.googleusercontent.com"


@pytest.fixture
def store(tmp_path: Path) -> RcloneConfigStore:
    return RcloneConfigStore(
        tmp_path / "config", tmp_path / "state", tmp_path / "cache"
    )


def add_token(store: RcloneConfigStore, account: AccountId) -> None:
    path = store.config_file(account)
    path.write_text(path.read_text().rstrip() + f"\ntoken = {TOKEN}\n")


class TestConfigStore:
    def test_one_private_file_per_account(
        self, store: RcloneConfigStore, tmp_path: Path
    ) -> None:
        path = store.write(AccountId("work"), DriveSettings())

        assert path == tmp_path / "config" / "work" / "rclone.conf"
        assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        assert path.read_text().splitlines()[:3] == [
            "[gdrive]",
            "type = drive",
            "scope = drive",
        ]
        assert store.config_file(AccountId("home")) != path

    def test_workdir_lives_in_state_not_cache(
        self, store: RcloneConfigStore, tmp_path: Path
    ) -> None:
        assert (
            store.workdir(AccountId("work")) == tmp_path / "state" / "work" / "bisync"
        )

    def test_rewrite_keeps_token_and_unknown_options(
        self, store: RcloneConfigStore
    ) -> None:
        account = AccountId("work")
        store.write(account, DriveSettings())
        add_token(store, account)
        path = store.config_file(account)
        path.write_text(path.read_text() + "root_folder_id = abc\n")

        store.write(account, DriveSettings())
        text = path.read_text()
        assert f"token = {TOKEN}" in text  # "%" kept intact
        assert "root_folder_id = abc" in text

    @pytest.mark.parametrize(
        ("before", "after"),
        [
            (DriveScope.FULL, DriveScope.READ_ONLY),
            (DriveScope.READ_ONLY, DriveScope.FULL),
        ],
    )
    def test_new_scope_drops_the_token_granted_for_the_old_one(
        self, store: RcloneConfigStore, before: DriveScope, after: DriveScope
    ) -> None:
        account = AccountId("work")
        store.write(account, DriveSettings(scope=before))
        add_token(store, account)
        store.write(account, DriveSettings(scope=after))
        assert not store.has_token(account)
        assert f"scope = {after.value}" in store.config_file(account).read_text()

    def test_settings_without_client_keep_the_stored_client(
        self, store: RcloneConfigStore
    ) -> None:
        account = AccountId("work")
        client = OAuthClient(client_id=CLIENT_ID, client_secret="s")
        store.write(account, DriveSettings.with_client(DriveScope.FULL, client))
        add_token(store, account)

        # E.g. starting a sync: it knows the account, not the credentials.
        store.write(account, DriveSettings(scope=DriveScope.FULL))
        assert store.client(account) == client
        assert store.has_token(account)

    def test_same_client_again_keeps_the_token(self, store: RcloneConfigStore) -> None:
        account = AccountId("work")
        client = OAuthClient(client_id=CLIENT_ID, client_secret="s")
        store.write(account, DriveSettings.with_client(DriveScope.FULL, client))
        add_token(store, account)
        store.write(account, DriveSettings.with_client(DriveScope.FULL, client))
        assert store.has_token(account)

    def test_new_client_drops_the_token_it_cannot_use(
        self, store: RcloneConfigStore
    ) -> None:
        account = AccountId("work")
        store.write(account, DriveSettings())
        add_token(store, account)
        client = OAuthClient(client_id=CLIENT_ID, client_secret="s")
        store.write(account, DriveSettings.with_client(DriveScope.FULL, client))
        assert not store.has_token(account)
        text = store.config_file(account).read_text()
        assert f"client_id = {CLIENT_ID}" in text
        assert "client_secret = s" in text

    def test_client_is_none_when_missing_or_damaged(
        self, store: RcloneConfigStore
    ) -> None:
        account = AccountId("work")
        assert store.client(account) is None
        store.write(account, DriveSettings())
        assert store.client(account) is None
        path = store.config_file(account)
        path.write_text(path.read_text() + "client_id = not-google\n")
        assert store.client(account) is None

    def test_has_token(self, store: RcloneConfigStore) -> None:
        account = AccountId("work")
        assert not store.has_token(account)  # no file at all
        store.write(account, DriveSettings())
        assert not store.has_token(account)
        add_token(store, account)
        assert store.has_token(account)

    @pytest.mark.parametrize("account_id", ["../escape", "a/b", ""])
    def test_rejects_unsafe_account_ids(
        self, store: RcloneConfigStore, account_id: str
    ) -> None:
        with pytest.raises(ValueError):
            store.config_file(AccountId(account_id))

    @pytest.mark.parametrize(
        "options",
        [
            {"client_id": "only-id"},
            {"client_secret": "only-secret"},
            {"client_id": "a\nb", "client_secret": "s"},
            {"client_id": " ", "client_secret": "s"},
        ],
    )
    def test_rejects_invalid_client(self, options: dict[str, str]) -> None:
        with pytest.raises(ValueError):
            DriveSettings(**options)  # type: ignore[arg-type]

    def test_default_roots_follow_xdg(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "c"))
        monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "s"))
        assert default_config_root() == tmp_path / "c" / "cloudsync-gui" / "rclone"
        assert default_state_root() == tmp_path / "s" / "cloudsync-gui" / "rclone"

    def test_default_root_is_never_rclones_own(self) -> None:
        assert default_config_root() != Path.home() / ".config" / "rclone"


class TestCommands:
    CONFIG = Path("/home/u/.config/cloudsync-gui/rclone/work/rclone.conf")
    CACHE = Path("/home/u/.cache/cloudsync-gui/rclone/work")
    FILES = RcloneAccountFiles(config_file=CONFIG, cache_dir=CACHE)

    @pytest.fixture
    def builder(self) -> GoogleDriveCommandBuilder:
        return GoogleDriveCommandBuilder(Path("/usr/bin/rclone"))

    def test_about(self, builder: GoogleDriveCommandBuilder) -> None:
        assert list(builder.about(self.FILES).arguments) == [
            "--config",
            str(self.CONFIG),
            "--cache-dir",
            str(self.CACHE),
            "--ask-password=false",
            "--color=NEVER",
            "about",
            "gdrive:",
            "--json",
        ]

    def test_list_folders_keeps_spaces_in_one_argument(
        self, builder: GoogleDriveCommandBuilder
    ) -> None:
        arguments = builder.list_folders(
            self.FILES, PurePosixPath("/My Docs")
        ).arguments
        assert "gdrive:/My Docs" in arguments
        assert "--dirs-only" in arguments

    def test_no_command_is_destructive(
        self, builder: GoogleDriveCommandBuilder
    ) -> None:
        for spec in (
            builder.about(self.FILES),
            builder.list_folders(self.FILES, PurePosixPath("/")),
        ):
            assert not FORBIDDEN_SUBCOMMANDS.intersection(spec.arguments)
            assert not FORBIDDEN_OPTIONS.intersection(spec.arguments)

    @pytest.mark.parametrize("path", ["Docs", "/a/../../etc"])
    def test_remote_path_must_be_safe(self, path: str) -> None:
        with pytest.raises(ValueError):
            remote_spec(PurePosixPath(path))

    def test_rejects_relative_files(self, builder: GoogleDriveCommandBuilder) -> None:
        with pytest.raises(ValueError):
            GoogleDriveCommandBuilder(Path("rclone"))
        with pytest.raises(ValueError):
            builder.about(RcloneAccountFiles(Path("rclone.conf"), self.CACHE))
        with pytest.raises(ValueError):
            builder.about(RcloneAccountFiles(self.CONFIG, Path("cache")))

    def test_user_rclone_variables_are_never_inherited(
        self, builder: GoogleDriveCommandBuilder
    ) -> None:
        for spec in (
            builder.about(self.FILES),
            builder.list_folders(self.FILES, PurePosixPath("/")),
        ):
            assert spec.removed_environment_prefixes == ("RCLONE_",)


class TestAboutParsing:
    def test_reads_all_fields(self) -> None:
        usage = parse_about_json(
            '{"total": 100, "used": 25, "free": 75, "trashed": 1, "other": 4}'
        )
        assert (usage.total, usage.used, usage.free, usage.trashed, usage.other) == (
            100,
            25,
            75,
            1,
            4,
        )

    def test_missing_fields_are_none(self) -> None:
        usage = parse_about_json('{"used": 25}')
        assert usage.total is None
        assert usage.used == 25

    @pytest.mark.parametrize(
        "text",
        [
            "not json",
            "[1, 2]",
            '{"used": "5"}',
            '{"used": true}',
            '{"used": 1.5}',
            '{"used": -1}',
        ],
    )
    def test_rejects_bad_output(self, text: str) -> None:
        with pytest.raises(ValueError):
            parse_about_json(text)


def test_settings_never_show_the_client_secret() -> None:
    settings = DriveSettings(
        client_id="123-abc.apps.googleusercontent.com", client_secret="s3cr3t-value"
    )
    assert "s3cr3t-value" not in repr(settings)
    assert "s3cr3t-value" not in str(settings)
    assert "123-abc.apps.googleusercontent.com" in repr(settings)
