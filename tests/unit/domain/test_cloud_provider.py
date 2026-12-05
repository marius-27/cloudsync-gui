"""The CloudProvider contract."""

import pytest

from cloudsync_gui.domain.contracts import CloudProvider
from cloudsync_gui.domain.models import ProviderType


def test_contract_cannot_be_instantiated() -> None:
    with pytest.raises(TypeError):
        CloudProvider()  # type: ignore[abstract]


def test_incomplete_implementation_is_rejected() -> None:
    class Incomplete(CloudProvider):
        @property
        def provider_type(self) -> ProviderType:
            return ProviderType.ONEDRIVE

    with pytest.raises(TypeError, match="abstract"):
        Incomplete()  # type: ignore[abstract]


def test_contract_methods() -> None:
    assert CloudProvider.__abstractmethods__ == {
        "provider_type",
        "check_engine",
        "start_sync",
        "sync_now",
        "stop_sync",
        "get_status",
    }
