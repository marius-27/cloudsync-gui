"""Serialize activity writes away from the graphical interface."""

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from cloudsync_gui.domain.contracts.activity_repository import ActivityRepository
from cloudsync_gui.domain.models.activity import ActivityEvent

_log = logging.getLogger(__name__)


class ActivityWriter:
    """Queue events in order and flush them when the application exits."""

    def __init__(self, repository: Callable[[], ActivityRepository]) -> None:
        self._factory = repository
        self._repository: ActivityRepository | None = None
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="activity"
        )

    def record(self, event: ActivityEvent) -> None:
        self._executor.submit(self._write, event)

    def _write(self, event: ActivityEvent) -> None:
        try:
            if self._repository is None:
                self._repository = self._factory()
            self._repository.append(event)
        except Exception:
            _log.exception("Could not save synchronization activity")

    def close(self) -> None:
        """Finish queued writes before the process exits."""
        self._executor.shutdown(wait=True)
