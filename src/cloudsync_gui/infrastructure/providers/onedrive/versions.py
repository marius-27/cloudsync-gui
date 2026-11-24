"""Which OneDrive client versions the application works with."""

from cloudsync_gui.infrastructure.processes.versions import Version

MINIMUM_SUPPORTED_VERSION: Version = (2, 5, 0)
"""The oldest client version the application supports.

The configuration and command-line options used by this application follow
the documentation of the 2.5 series, and the 2.5 client stores data that
2.4.x cannot read. Older clients are therefore not supported.
"""


def is_supported(version: Version | None) -> bool:
    """Whether ``version`` is known and at least the minimum supported one."""
    return version is not None and version >= MINIMUM_SUPPORTED_VERSION
