"""Information about the external program that performs synchronization."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True, kw_only=True)
class EngineInfo:
    """Whether a sync engine is installed, and whether it can be used (FR-02).

    ``version`` is None when the engine is missing or its version could not
    be determined. ``supported`` is False when an installed engine's version
    is too old or unknown, so the application cannot rely on its behaviour.
    """

    name: str
    installed: bool
    version: str | None = None
    supported: bool = True
    minimum_version: str | None = None
    """The oldest version the application supports, for error messages."""
    unsupported_reason: str | None = None
    """Why an installed engine cannot be used, when it is not just its age."""

    @property
    def usable(self) -> bool:
        """Whether the engine is installed and its version is supported."""
        return self.installed and self.supported
