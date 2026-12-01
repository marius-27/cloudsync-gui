"""Export existing log files after another pass of credential redaction."""

import json
import os
import re
import tempfile
from contextlib import suppress
from pathlib import Path

from cloudsync_gui.infrastructure.logs.redaction import REDACTED, redact
from cloudsync_gui.infrastructure.logs.setup import LOG_BACKUPS, default_log_file

_SECRET_KEY = re.compile(r"(?i)(?:^|_)(?:password|passwd|secret|token|pass)$")


def _sanitize(value: object) -> object:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [_sanitize(item) for item in value]
    if isinstance(value, dict):
        return {
            redact(str(key)): REDACTED
            if _SECRET_KEY.search(str(key))
            else _sanitize(item)
            for key, item in value.items()
        }
    return value


def export_logs(destination: Path, *, log_file: Path | None = None) -> None:
    """Export rotated and current logs, oldest first; never replace a source."""
    current = log_file or default_log_file()
    sources = [
        current.with_name(f"{current.name}.{n}") for n in range(LOG_BACKUPS, 0, -1)
    ]
    sources.append(current)
    target = destination.resolve()
    if any(target == source.resolve() for source in sources):
        raise ValueError("The export destination is an application log file")
    existing = [source for source in sources if source.exists()]
    if not existing:
        raise FileNotFoundError("No application logs are available")
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination.parent, delete=False
        ) as output:
            temporary = output.name
            for source in existing:
                with source.open(encoding="utf-8", errors="replace") as stream:
                    for line in stream:
                        try:
                            parsed = json.loads(line)
                        except ValueError, RecursionError:
                            cleaned = redact(line.rstrip("\r\n"))
                        else:
                            cleaned = json.dumps(_sanitize(parsed), ensure_ascii=False)
                        output.write(cleaned + "\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            with suppress(FileNotFoundError):
                os.unlink(temporary)
