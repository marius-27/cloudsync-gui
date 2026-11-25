"""The application's log: a private file plus the terminal, both redacted."""

import io
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TextIO

from cloudsync_gui.infrastructure.locations import application_directories
from cloudsync_gui.infrastructure.logs.redaction import redact
from cloudsync_gui.infrastructure.permissions import (
    PRIVATE_FILE_MODE,
    make_private_directory,
)

LOGGER_NAME = "cloudsync_gui"
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
MAX_LOG_BYTES = 1024 * 1024
LOG_BACKUPS = 3


def default_log_file() -> Path:
    """``$XDG_STATE_HOME/cloudsync-gui/logs/cloudsync-gui.log``."""
    state = application_directories()[1]
    return state / "logs" / "cloudsync-gui.log"


class RedactingFilter(logging.Filter):
    """Rewrites each record so that no credential reaches any handler.

    The message is formatted with its arguments first and then redacted, so
    a secret passed as an argument is caught too; the same is done for the
    traceback of an exception and for stack information.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:
            text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = redact(text)
            record.exc_info = None
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


class PrivateRotatingFileHandler(RotatingFileHandler):
    """A rotating log file created readable only by the user (0600)."""

    def _open(self) -> io.TextIOWrapper:
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
        descriptor = os.open(self.baseFilename, flags, PRIVATE_FILE_MODE)
        return os.fdopen(descriptor, "a", encoding=self.encoding or "utf-8")


def configure_logging(
    log_file: Path | None = None,
    *,
    level: int = logging.INFO,
    stream: TextIO | None = None,
) -> logging.Logger:
    """Send the application's log records, redacted, to a file and stderr.

    Safe to call again: previous handlers are replaced, not duplicated.
    """
    path = log_file or default_log_file()
    make_private_directory(path.parent, private_from=path.parent)

    logger = logging.getLogger(LOGGER_NAME)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.setLevel(level)
    logger.propagate = False

    formatter = logging.Formatter(LOG_FORMAT)
    redacting = RedactingFilter()
    handlers: list[logging.Handler] = [
        PrivateRotatingFileHandler(
            path, maxBytes=MAX_LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
        ),
        logging.StreamHandler(stream if stream is not None else sys.stderr),
    ]
    for handler in handlers:
        handler.setFormatter(formatter)
        handler.addFilter(redacting)
        logger.addHandler(handler)
    return logger
