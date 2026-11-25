"""Interfaces that the outer layers must implement."""

from cloudsync_gui.domain.contracts.account_repository import AccountRepository
from cloudsync_gui.domain.contracts.cloud_provider import CloudProvider

__all__ = ["AccountRepository", "CloudProvider"]
