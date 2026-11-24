"""Information about the external program that performs synchronization."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class EngineInfo:
    """Whether a sync engine is installed, and which version (FR-02).

    ``version`` is None when the engine is missing or its version could not
    be determined.
    """

    name: str
    installed: bool
    version: str | None = None
