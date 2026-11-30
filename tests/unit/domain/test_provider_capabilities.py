"""Capabilities reflect the provider features available in CloudSync."""

from dataclasses import FrozenInstanceError

import pytest

from cloudsync_gui.domain.models import (
    ProviderCapabilities,
    ProviderType,
    provider_capabilities,
)


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        (ProviderType.ONEDRIVE, ProviderCapabilities(True, True)),
        (ProviderType.GOOGLE_DRIVE, ProviderCapabilities(True, False)),
    ],
)
def test_provider_capabilities(
    provider: ProviderType, expected: ProviderCapabilities
) -> None:
    assert provider_capabilities(provider) == expected


def test_capabilities_are_immutable() -> None:
    capabilities = provider_capabilities(ProviderType.ONEDRIVE)
    with pytest.raises(FrozenInstanceError):
        capabilities.selective_sync = False  # type: ignore[misc]
