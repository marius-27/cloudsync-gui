"""The real OneDrive client reads the rules written for a selection (D28).

``--display-config`` needs no account and changes nothing.
"""

import shutil
import subprocess
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SelectiveSync,
    SyncTarget,
)
from cloudsync_gui.infrastructure.providers.onedrive import OneDriveCommandBuilder
from cloudsync_gui.infrastructure.providers.onedrive.config import (
    OneDriveConfig,
    OneDriveConfigStore,
)

REAL_ONEDRIVE = shutil.which("onedrive")
pytestmark = pytest.mark.skipif(REAL_ONEDRIVE is None, reason="onedrive not installed")


def display_config(tmp_path: Path, selection: SelectiveSync) -> str:
    assert REAL_ONEDRIVE is not None
    store = OneDriveConfigStore(tmp_path / "config")
    account = CloudAccount(
        id=AccountId("personal"),
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=SyncTarget(
            local_path=tmp_path / "OneDrive",
            remote_path=PurePosixPath("/"),
            selection=selection,
        ),
    )
    written = store.write(account.id, OneDriveConfig.for_account(account))
    spec = OneDriveCommandBuilder(Path(REAL_ONEDRIVE)).display_config(
        written.config_dir
    )
    result = subprocess.run(
        [str(spec.program), *spec.arguments],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    return result.stdout


def test_only_some_folders_is_read_as_sync_list(tmp_path: Path) -> None:
    output = display_config(
        tmp_path,
        SelectiveSync.only(
            ["Documents", "Photos [2023]/Best"], ["Documents/Old Stuff"]
        ),
    )
    assert "Selective sync 'sync_list' configured         = true" in output
    assert (
        "Changes made here will be overwritten.\n/Documents\n/Photos [2023]/Best\n"
        in output
    )
    assert (
        "Config option 'skip_dir'                      = /Documents/Old Stuff\n"
        in output
    )


def test_everything_except_is_read_as_skip_dir(tmp_path: Path) -> None:
    output = display_config(
        tmp_path, SelectiveSync.everything_except("Videos", "Music/Live")
    )
    assert (
        "Config option 'skip_dir'                      = /Music/Live|/Videos" in output
    )
    assert "Selective sync 'sync_list' configured         = false" in output
