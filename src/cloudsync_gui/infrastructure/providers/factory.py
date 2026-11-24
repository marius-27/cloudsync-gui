"""Creates the provider for each cloud service (Factory Pattern)."""

from collections.abc import Callable

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import ProviderType

type ProviderCreator = Callable[[], CloudProvider]
"""Builds a new provider instance."""


class UnsupportedProviderError(LookupError):
    """No provider has been registered for a cloud service."""


class ProviderFactory:
    """Creates and keeps one provider per cloud service.

    Adapters are registered with a creator function, so the factory never
    imports a concrete adapter. Adding a cloud service means registering one
    more creator, without changing this class (Open/Closed Principle).

    Each provider is created on first use and then reused, because a provider
    tracks the engine processes of all accounts of its service.
    """

    def __init__(self) -> None:
        self._creators: dict[ProviderType, ProviderCreator] = {}
        self._instances: dict[ProviderType, CloudProvider] = {}

    def register(self, provider_type: ProviderType, creator: ProviderCreator) -> None:
        """Register how to build the provider for ``provider_type``.

        Raises:
            ValueError: A provider is already registered for this service.
        """
        if provider_type in self._creators:
            raise ValueError(f"A provider is already registered for {provider_type}")
        self._creators[provider_type] = creator

    def get(self, provider_type: ProviderType) -> CloudProvider:
        """Return the provider for ``provider_type``, creating it on first use.

        Its signature matches ``ProviderResolver``, so ``factory.get`` can be
        passed directly to ``SyncService``.

        Raises:
            UnsupportedProviderError: Nothing is registered for this service.
            TypeError: The creator built a provider for another service.
        """
        if provider_type in self._instances:
            return self._instances[provider_type]

        creator = self._creators.get(provider_type)
        if creator is None:
            raise UnsupportedProviderError(
                f"No provider is registered for {provider_type}"
            )

        provider = creator()
        if provider.provider_type is not provider_type:
            raise TypeError(
                f"Provider registered for {provider_type} handles "
                f"{provider.provider_type} instead"
            )

        self._instances[provider_type] = provider
        return provider

    @property
    def supported_providers(self) -> frozenset[ProviderType]:
        """The cloud services that have a registered provider."""
        return frozenset(self._creators)
