"""Removing credentials from any text before it is logged or exported.

Two complementary nets:

* patterns for every shape of credential the application handles: OAuth
  tokens (Google ``ya29.``/``1//``, Microsoft ``M.C…``/``Ew…``, JWTs),
  client secrets (``GOCSPX-``), ``key=value`` and JSON fields with
  credential names, codes in redirect addresses, Bearer headers and
  variables such as ``RCLONE_CONFIG_PASS=``;
* the exact values of secrets the application has seen (keyring passwords
  are random strings no pattern could recognise).

Redaction is applied to the final text, after formatting, so a secret is
caught however it got into a message: argument, exception, engine output.
"""

import re
import threading

REDACTED = "***"
MIN_KNOWN_SECRET_LENGTH = 6
"""Shorter values would mask ordinary words; real secrets are far longer."""

_CREDENTIAL_KEYS = (
    r"access_token|refresh_token|id_token|client_secret|password|passwd|"
    r"config_pass|token|secret"
)

_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # "refresh_token": "…", client_secret = …, token: … (quoted or not)
    (
        re.compile(
            rf"""(?i)(["']?\b(?:{_CREDENTIAL_KEYS})\b["']?\s*[:=]\s*)"""
            r"""(?:"[^"]*"|'[^']*'|[^\s,;&}]+)"""
        ),
        rf"\1{REDACTED}",
    ),
    # ?code=…&access_token=… in addresses
    (
        re.compile(
            rf"(?i)([?&#](?:code|{_CREDENTIAL_KEYS})=)[^&#\s\"']+",
        ),
        rf"\1{REDACTED}",
    ),
    # RCLONE_CONFIG_PASS=…, RCLONE_DRIVE_CLIENT_SECRET=…
    (
        re.compile(r"\b([A-Z][A-Z0-9_]*(?:PASS|PASSWORD|SECRET|TOKEN)[A-Z0-9_]*=)\S+"),
        rf"\1{REDACTED}",
    ),
    (re.compile(r"(?i)\b(Bearer\s+)[A-Za-z0-9\-._~+/]+=*"), rf"\1{REDACTED}"),
    # Well-known token shapes, wherever they appear.
    (re.compile(r"\bya29\.[A-Za-z0-9_\-.]+"), REDACTED),
    (re.compile(r"\b1//[A-Za-z0-9_\-.]+"), REDACTED),
    (re.compile(r"\bGOCSPX-[A-Za-z0-9_\-]+"), REDACTED),
    (re.compile(r"\bM\.[A-Z][A-Za-z0-9]*_[A-Za-z0-9!*$_\-.]+"), REDACTED),
    (re.compile(r"\bEw[A-Za-z0-9+/=]{60,}"), REDACTED),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"), REDACTED),
)

_known_secrets: set[str] = set()
_known_lock = threading.Lock()


def remember_secret(value: str) -> None:
    """Mask this exact value from now on, wherever it appears."""
    if len(value) >= MIN_KNOWN_SECRET_LENGTH:
        with _known_lock:
            _known_secrets.add(value)


def forget_known_secrets() -> None:
    """For tests: start again from no known values."""
    with _known_lock:
        _known_secrets.clear()


def redact(text: str) -> str:
    """``text`` with every recognisable credential replaced by ``***``."""
    with _known_lock:
        known = sorted(_known_secrets, key=len, reverse=True)
    for value in known:
        text = text.replace(value, REDACTED)
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    return text
