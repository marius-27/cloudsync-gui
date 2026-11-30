"""The wizard that describes a new account."""

from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

import pytest
from pytestqt.qtbot import QtBot

from cloudsync_gui.domain.models import (
    AccountId,
    AccountProfile,
    CloudAccount,
    FolderRules,
    ProviderType,
    SyncDirection,
    SyncTarget,
)
from cloudsync_gui.infrastructure.folders import check_sync_folder
from cloudsync_gui.presentation.dialogs import AccountWizard
from cloudsync_gui.presentation.dialogs.account_wizard import (
    suggest_folder,
    unique_name,
)

NOW = datetime(2026, 11, 25, 12, 0, tzinfo=UTC)


def existing_profile(name: str, folder: Path) -> AccountProfile:
    return AccountProfile(
        account=CloudAccount(
            id=AccountId("onedrive-existing"),
            display_name=name,
            provider=ProviderType.ONEDRIVE,
            sync_target=SyncTarget(local_path=folder, remote_path=PurePosixPath("/")),
        ),
        created_at=NOW,
    )


def make_wizard(
    qtbot: QtBot,
    home: Path,
    provider: ProviderType = ProviderType.ONEDRIVE,
    existing: tuple[AccountProfile, ...] = (),
) -> AccountWizard:
    wizard = AccountWizard(provider, existing, home=home, clock=lambda: NOW)
    qtbot.addWidget(wizard)
    return wizard


def test_unique_name() -> None:
    assert unique_name("OneDrive", set()) == "OneDrive"
    assert unique_name("OneDrive", {"onedrive", "OneDrive 2"}) == "OneDrive 3"


def test_suggest_folder(tmp_path: Path) -> None:
    assert suggest_folder(ProviderType.GOOGLE_DRIVE, tmp_path, set()) == (
        tmp_path / "GoogleDrive"
    )
    assert suggest_folder(ProviderType.ONEDRIVE, tmp_path, {tmp_path / "OneDrive"}) == (
        tmp_path / "OneDrive 2"
    )


def test_defaults_build_a_valid_profile(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path)
    assert wizard.details_page.isComplete()

    profile = wizard.profile()
    assert profile is not None
    assert profile.display_name == "OneDrive"
    assert profile.account.sync_target.local_path == tmp_path / "OneDrive"
    assert profile.account.sync_target.direction is SyncDirection.BIDIRECTIONAL
    assert profile.created_at == NOW
    assert profile.id.startswith("onedrive-")


def test_second_account_gets_distinct_suggestions(qtbot: QtBot, tmp_path: Path) -> None:
    existing = existing_profile("OneDrive", tmp_path / "OneDrive")
    wizard = make_wizard(qtbot, tmp_path, existing=(existing,))
    assert wizard.details_page.name_edit.text() == "OneDrive 2"
    assert wizard.details_page.folder_edit.text() == str(tmp_path / "OneDrive 2")


def test_user_choices_are_used(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path, ProviderType.GOOGLE_DRIVE)
    page = wizard.details_page
    page.name_edit.setText("  Work Drive  ")
    page.folder_edit.setText(str(tmp_path / "Work"))
    page.direction_combo.setCurrentIndex(
        page.direction_combo.findData(SyncDirection.DOWNLOAD_ONLY.value)
    )

    profile = wizard.profile()
    assert profile is not None
    assert profile.display_name == "Work Drive"
    assert profile.account.sync_target.local_path == tmp_path / "Work"
    assert profile.account.sync_target.direction is SyncDirection.DOWNLOAD_ONLY


def test_tilde_is_expanded(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path)
    wizard.details_page.folder_edit.setText("~/CloudSyncTestFolder")
    assert wizard.details_page.folder == Path.home() / "CloudSyncTestFolder"


@pytest.mark.parametrize(
    ("name", "folder", "message"),
    [
        ("", "OneDrive", "Enter a name"),
        ("onedrive", "Elsewhere", "already has this name"),
        ("New", "relative/path", "full folder path"),
        ("New", "OneDrive", "already uses this folder"),
        ("New", "a-file", "is a file"),
    ],
)
def test_invalid_details_block_the_wizard(
    qtbot: QtBot, tmp_path: Path, name: str, folder: str, message: str
) -> None:
    (tmp_path / "a-file").write_text("x")
    existing = existing_profile("OneDrive", tmp_path / "OneDrive")
    wizard = make_wizard(qtbot, tmp_path, existing=(existing,))
    page = wizard.details_page
    page.name_edit.setText(name)
    page.folder_edit.setText(
        folder if folder.startswith("relative") else str(tmp_path / folder)
    )

    assert not page.isComplete()
    assert message in page.error_label.text()
    assert wizard.profile() is None


def test_summary_tells_nothing_syncs_yet(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path)
    wizard.show()
    wizard.next()
    text = wizard.summary_page.summary_label.text()
    assert "OneDrive" in text
    assert "Nothing is synchronized yet" in text


def test_wizard_creates_no_folder(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path)
    assert wizard.profile() is not None
    assert not (tmp_path / "OneDrive").exists()


# --- the user's own Google OAuth client (FR-09) ---------------------------

CLIENT_ID = "123-abc.apps.googleusercontent.com"


def test_onedrive_wizard_has_no_google_page(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path)
    assert wizard.google_client_page is None
    assert wizard.oauth_client() is None


def test_google_wizard_uses_rclone_client_by_default(
    qtbot: QtBot, tmp_path: Path
) -> None:
    wizard = make_wizard(qtbot, tmp_path, ProviderType.GOOGLE_DRIVE)
    page = wizard.google_client_page
    assert page is not None
    assert page.isComplete()
    assert not page.client_id_edit.isEnabled()
    assert wizard.oauth_client() is None


def test_own_client_must_be_complete_and_valid(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path, ProviderType.GOOGLE_DRIVE)
    page = wizard.google_client_page
    assert page is not None
    page.use_own_client.setChecked(True)
    assert page.client_id_edit.isEnabled()
    assert not page.isComplete()

    page.client_id_edit.setText("GOCSPX-pasted-in-the-wrong-field")
    page.client_secret_edit.setText("s")
    assert not page.isComplete()
    assert ".apps.googleusercontent.com" in page.error_label.text()

    page.client_id_edit.setText(f"  {CLIENT_ID} ")
    page.client_secret_edit.setText("GOCSPX-secret")
    assert page.isComplete()
    client = wizard.oauth_client()
    assert client is not None
    assert client.client_id == CLIENT_ID
    assert client.client_secret == "GOCSPX-secret"


def test_secret_is_hidden_and_not_in_the_profile(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path, ProviderType.GOOGLE_DRIVE)
    page = wizard.google_client_page
    assert page is not None
    assert (
        page.client_secret_edit.echoMode() is page.client_secret_edit.EchoMode.Password
    )
    page.use_own_client.setChecked(True)
    page.client_id_edit.setText(CLIENT_ID)
    page.client_secret_edit.setText("GOCSPX-secret")
    assert "GOCSPX-secret" not in repr(wizard.profile())


def test_unchecking_goes_back_to_rclone_client(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path, ProviderType.GOOGLE_DRIVE)
    page = wizard.google_client_page
    assert page is not None
    page.use_own_client.setChecked(True)
    page.client_id_edit.setText(CLIENT_ID)
    page.client_secret_edit.setText("s")
    page.use_own_client.setChecked(False)
    assert wizard.oauth_client() is None
    assert page.isComplete()


def test_summary_names_the_google_client(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path, ProviderType.GOOGLE_DRIVE)
    page = wizard.google_client_page
    assert page is not None
    wizard.summary_page.initializePage()
    assert "shared client" in wizard.summary_page.summary_label.text()
    page.use_own_client.setChecked(True)
    page.client_id_edit.setText(CLIENT_ID)
    page.client_secret_edit.setText("GOCSPX-secret")
    wizard.summary_page.initializePage()
    text = wizard.summary_page.summary_label.text()
    assert CLIENT_ID in text
    assert "GOCSPX-secret" not in text


# --- private data is never synchronized ------------------------------------


@pytest.mark.parametrize("folder", [".config", ".config/onedrive", "."])
def test_folder_with_private_data_is_refused(
    qtbot: QtBot, tmp_path: Path, folder: str
) -> None:
    wizard = AccountWizard(
        ProviderType.ONEDRIVE,
        home=tmp_path,
        protected_folders=[tmp_path / ".config"],
        clock=lambda: NOW,
    )
    qtbot.addWidget(wizard)
    page = wizard.details_page
    page.folder_edit.setText(str(tmp_path / folder))
    assert not page.isComplete()
    assert "~/.config" in page.error_label.text()
    assert wizard.profile() is None

    page.folder_edit.setText(str(tmp_path / "OneDrive"))
    assert page.isComplete()


def test_automatic_start_is_off_unless_ticked(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = make_wizard(qtbot, tmp_path, ProviderType.GOOGLE_DRIVE)
    check = wizard.details_page.start_automatically_check
    assert not check.isChecked()
    profile = wizard.profile()
    assert profile is not None
    assert not profile.start_automatically

    check.setChecked(True)
    profile = wizard.profile()
    assert profile is not None
    assert profile.start_automatically


def checked_wizard(
    qtbot: QtBot, home: Path, existing: tuple[AccountProfile, ...] = ()
) -> AccountWizard:
    """A wizard checking folders as the application does, ``home`` being
    the home folder (it lies in /tmp, which the real rules refuse)."""
    rules = FolderRules(protected=(home / ".config",), home=home)
    wizard = AccountWizard(
        ProviderType.GOOGLE_DRIVE,
        existing,
        home=home,
        check_folder=lambda folder, direction, others: check_sync_folder(
            folder, direction, rules, others=others, may_be_missing=True
        ),
        clock=lambda: NOW,
    )
    qtbot.addWidget(wizard)
    return wizard


def test_a_folder_sharing_files_with_another_account_is_refused(
    qtbot: QtBot, tmp_path: Path
) -> None:
    existing = existing_profile("Work", tmp_path / "Drive")
    wizard = checked_wizard(qtbot, tmp_path, (existing,))
    page = wizard.details_page
    page.folder_edit.setText(str(tmp_path / "Drive" / "Team"))
    assert not page.isComplete()
    assert "shares files with the folder of 'Work'" in page.error_label.text()


def test_the_direction_decides_whether_writing_is_needed(
    qtbot: QtBot, tmp_path: Path
) -> None:
    folder = tmp_path / "Archive"
    folder.mkdir()
    folder.chmod(0o500)
    try:
        wizard = checked_wizard(qtbot, tmp_path)
        page = wizard.details_page
        page.folder_edit.setText(str(folder))
        assert not page.isComplete()
        assert "not allowed to write" in page.error_label.text()

        upload = page.direction_combo.findData(SyncDirection.UPLOAD_ONLY.value)
        with qtbot.waitSignal(page.completeChanged):
            page.direction_combo.setCurrentIndex(upload)
        assert page.isComplete()
    finally:
        folder.chmod(0o700)


def test_settings_folders_are_refused(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = checked_wizard(qtbot, tmp_path)
    page = wizard.details_page
    page.folder_edit.setText(str(tmp_path / ".config" / "Drive"))
    assert not page.isComplete()
    assert "must never be uploaded" in page.error_label.text()


def test_a_folder_to_create_is_announced(qtbot: QtBot, tmp_path: Path) -> None:
    wizard = checked_wizard(qtbot, tmp_path)
    wizard.details_page.folder_edit.setText(str(tmp_path / "New Drive"))
    assert wizard.details_page.isComplete()
    wizard.show()
    wizard.next()  # the Google client page
    wizard.next()
    assert "created when the account is added" in (
        wizard.summary_page.summary_label.text()
    )
    assert not (tmp_path / "New Drive").exists()  # the wizard creates nothing
