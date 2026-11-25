"""Application logging, always free of credentials."""

from cloudsync_gui.infrastructure.logs.redaction import (
    REDACTED,
    forget_known_secrets,
    redact,
    remember_secret,
)
from cloudsync_gui.infrastructure.logs.setup import (
    LOGGER_NAME,
    RedactingFilter,
    configure_logging,
    default_log_file,
)

__all__ = [
    "LOGGER_NAME",
    "REDACTED",
    "RedactingFilter",
    "configure_logging",
    "default_log_file",
    "forget_known_secrets",
    "redact",
    "remember_secret",
]
