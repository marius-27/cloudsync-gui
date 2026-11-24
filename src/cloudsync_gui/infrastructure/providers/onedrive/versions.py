"""Which OneDrive client versions the application works with."""

import re

type Version = tuple[int, int, int]

MINIMUM_SUPPORTED_VERSION: Version = (2, 5, 0)
"""The oldest client version the application supports.

The configuration and command-line options used by this application follow
the documentation of the 2.5 series, and the 2.5 client stores data that
2.4.x cannot read. Older clients are therefore not supported.
"""

_VERSION_PATTERN = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


def parse_version(text: str) -> Version | None:
    """Extract ``(major, minor, patch)`` from text such as ``onedrive v2.5.12``.

    Extra text around the number, as in distribution builds like
    ``v2.5.12-1-g1a2b3c4``, is ignored. Returns None if no version is found.
    """
    match = _VERSION_PATTERN.search(text)
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def format_version(version: Version) -> str:
    """Show a version the way the client does, e.g. ``v2.5.0``."""
    return "v" + ".".join(str(part) for part in version)


def is_supported(version: Version | None) -> bool:
    """Whether ``version`` is known and at least the minimum supported one."""
    return version is not None and version >= MINIMUM_SUPPORTED_VERSION
