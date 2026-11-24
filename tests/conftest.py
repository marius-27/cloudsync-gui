"""Shared fixtures."""

import os
from collections.abc import Iterator

# Run Qt without a display, so GUI tests also work in CI and over SSH.
# Must be set before Qt is first imported.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    AccountId,
    CloudAccount,
    ProviderType,
    SyncTarget,
)


@pytest.fixture
def sync_target() -> SyncTarget:
    return SyncTarget(
        local_path=Path("/home/user/OneDrive"),
        remote_path=PurePosixPath("/"),
    )


@pytest.fixture
def onedrive_account(sync_target: SyncTarget) -> CloudAccount:
    return CloudAccount(
        id=AccountId("onedrive-personal"),
        display_name="Personal",
        provider=ProviderType.ONEDRIVE,
        sync_target=sync_target,
    )


@pytest.fixture
def google_account(sync_target: SyncTarget) -> CloudAccount:
    return CloudAccount(
        id=AccountId("google-work"),
        display_name="Work",
        provider=ProviderType.GOOGLE_DRIVE,
        sync_target=sync_target,
    )


@pytest.fixture(autouse=True)
def _reset_theme(request: pytest.FixtureRequest) -> Iterator[None]:
    """Undo theme changes after each GUI test, since QApplication is shared."""
    yield
    if "qapp" in request.fixturenames:
        from PySide6.QtWidgets import QApplication

        from cloudsync_gui.presentation.themes import Theme, apply_theme

        app = QApplication.instance()
        if isinstance(app, QApplication):
            apply_theme(app, Theme.SYSTEM)
