"""Recognizes rclone's messages about an unusable Google sign-in."""

_AUTHENTICATION_MARKERS = (
    "config reconnect",
    "invalid_grant",
    "empty token found",
    "Token has been expired or revoked",
)
"""rclone v1.76.0 asks for "rclone config reconnect" whenever it cannot get a
token ("failed to get token - please run: …", "empty token found - please
run …"); Google answers ``invalid_grant`` for an expired or revoked one."""


def is_authentication_failure(text: str) -> bool:
    """Whether an rclone log line says the Google sign-in must be renewed."""
    return any(marker in text for marker in _AUTHENTICATION_MARKERS)
