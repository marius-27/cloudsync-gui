"""Capabilities exposed by the application's provider integrations.

These describe what CloudSync currently implements with its configured engines,
not every feature offered by the cloud services themselves.
"""

from dataclasses import dataclass

from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.domain.models.scheduling import has_continuous_mode
from cloudsync_gui.domain.models.selection import supports_selection


@dataclass(frozen=True, slots=True)
class ProviderCapabilities:
    """Available synchronization features for a provider integration."""

    selective_sync: bool
    continuous_sync: bool


def provider_capabilities(provider: ProviderType) -> ProviderCapabilities:
    """Describe features implemented for ``provider`` by CloudSync."""
    return ProviderCapabilities(
        selective_sync=supports_selection(provider),
        continuous_sync=has_continuous_mode(provider),
    )
