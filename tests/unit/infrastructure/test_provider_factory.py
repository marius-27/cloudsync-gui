"""ProviderFactory registration and creation."""

import pytest

from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import CloudAccount, ProviderType, SyncState
from cloudsync_gui.infrastructure.providers import (
    ProviderFactory,
    UnsupportedProviderError,
)
from tests.fakes import FakeProvider


@pytest.fixture
def factory() -> ProviderFactory:
    factory = ProviderFactory()
    factory.register(ProviderType.ONEDRIVE, FakeProvider)
    return factory


def test_lists_supported_providers(factory: ProviderFactory) -> None:
    assert factory.supported_providers == {ProviderType.ONEDRIVE}


def test_creates_provider_lazily_and_once() -> None:
    created: list[FakeProvider] = []

    def create() -> FakeProvider:
        provider = FakeProvider()
        created.append(provider)
        return provider

    factory = ProviderFactory()
    factory.register(ProviderType.ONEDRIVE, create)
    assert created == []

    first = factory.get(ProviderType.ONEDRIVE)
    second = factory.get(ProviderType.ONEDRIVE)

    assert first is second
    assert created == [first]


def test_rejects_unregistered_provider(factory: ProviderFactory) -> None:
    with pytest.raises(UnsupportedProviderError):
        factory.get(ProviderType.GOOGLE_DRIVE)


def test_rejects_duplicate_registration(factory: ProviderFactory) -> None:
    with pytest.raises(ValueError, match="already registered"):
        factory.register(ProviderType.ONEDRIVE, FakeProvider)


def test_rejects_provider_for_another_service() -> None:
    factory = ProviderFactory()
    factory.register(ProviderType.GOOGLE_DRIVE, FakeProvider)

    with pytest.raises(TypeError, match="handles onedrive"):
        factory.get(ProviderType.GOOGLE_DRIVE)


def test_plugs_into_sync_service(
    factory: ProviderFactory, onedrive_account: CloudAccount
) -> None:
    service = SyncService(factory.get)
    service.start(onedrive_account)

    assert service.status(onedrive_account).state is SyncState.STARTING
