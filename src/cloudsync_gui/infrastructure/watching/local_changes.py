"""Watching account folders for local changes, with inotify (watchdog).

``QFileSystemWatcher`` was not enough: it reports neither a file edited in
place nor anything inside subfolders, unless every file and folder is
added by hand. watchdog's inotify observer watches a whole tree, folders
created later included.

watchdog delivers events on its own thread. They are reduced there to "this
account changed" and handed to the Qt event loop at most once until the
loop has taken them, so copying thousands of files does not flood it.
"""

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot
from watchdog.events import (
    DirCreatedEvent,
    DirDeletedEvent,
    DirMovedEvent,
    EventsLostEvent,
    FileAttribEvent,
    FileClosedEvent,
    FileCreatedEvent,
    FileDeletedEvent,
    FileModifiedEvent,
    FileMovedEvent,
    FileSystemEvent,
    FileSystemEventHandler,
)
from watchdog.observers import Observer
from watchdog.observers.api import BaseObserver, ObservedWatch

from cloudsync_gui.domain.models import AccountId

_log = logging.getLogger(__name__)

_REPORTED_EVENTS: list[type[FileSystemEvent]] = [
    FileCreatedEvent,
    FileDeletedEvent,
    FileModifiedEvent,
    FileMovedEvent,
    FileClosedEvent,  # closed after writing
    FileAttribEvent,  # e.g. a new modification time, which engines compare
    DirCreatedEvent,
    DirDeletedEvent,
    DirMovedEvent,
    EventsLostEvent,  # the kernel queue overflowed: assume a change
]
"""Opening or reading a file, or a folder's own timestamp changing because
of an entry already reported, is not a change worth a run."""

_ENGINE_TEMPORARY_SUFFIXES = (".partial",)
"""rclone writes a download to ``<name>.<hash>.partial`` and renames it at
the end; the rename itself is still reported, under the final name."""


def _is_engine_temporary(path: bytes | str) -> bool:
    name = path.decode(errors="replace") if isinstance(path, bytes) else path
    return name.endswith(_ENGINE_TEMPORARY_SUFFIXES)


class _Relay(QObject):
    """Carries "account changed" from watchdog's thread to the Qt thread."""

    changed = Signal(str)

    def __init__(self, deliver: Callable[[str], None]) -> None:
        super().__init__()
        self._deliver = deliver
        # Created on the Qt thread: emitting from another one queues the
        # call to this object's slot on the Qt event loop.
        self.changed.connect(self._on_changed)

    @Slot(str)
    def _on_changed(self, account_id: str) -> None:
        self._deliver(account_id)


class _AccountHandler(FileSystemEventHandler):
    def __init__(self, account_id: AccountId, notify: Callable[[AccountId], None]):
        self._account_id = account_id
        self._notify = notify

    def dispatch(self, event: FileSystemEvent) -> None:
        if isinstance(event, EventsLostEvent):
            self._notify(self._account_id)
            return
        if _is_engine_temporary(event.src_path) and (
            not event.dest_path or _is_engine_temporary(event.dest_path)
        ):
            return
        self._notify(self._account_id)


class WatchdogChangeMonitor:
    """A :class:`~cloudsync_gui.application.scheduling.LocalChangeWatcher`.

    Create it on the Qt thread; ``on_change`` is called there, with the
    account whose folder changed. Call :meth:`shutdown` before quitting.
    """

    def __init__(
        self,
        on_change: Callable[[AccountId], None],
        *,
        observer_factory: Callable[[], BaseObserver] = Observer,
    ) -> None:
        self._on_change = on_change
        self._observer_factory = observer_factory
        self._observer: BaseObserver | None = None
        self._watches: dict[AccountId, tuple[Path, ObservedWatch]] = {}
        self._lock = threading.Lock()
        self._pending: set[AccountId] = set()
        """Accounts handed to the Qt thread but not delivered yet."""
        self._relay = _Relay(self._deliver)

    def watch(self, account_id: AccountId, folder: Path) -> bool:
        current = self._watches.get(account_id)
        if current is not None and current[0] == folder:
            return True
        self.unwatch(account_id)
        if not folder.is_dir():
            _log.warning(
                "Local changes of %s are not watched: %s is not a folder",
                account_id,
                folder,
            )
            return False
        observer = self._running_observer()
        try:
            watch = observer.schedule(
                _AccountHandler(account_id, self._notify),
                folder,
                recursive=True,
                event_filter=_REPORTED_EVENTS,
            )
        except OSError as error:
            # Most often the inotify limit (fs.inotify.max_user_watches).
            _log.warning(
                "Local changes of %s are not watched in %s: %s",
                account_id,
                folder,
                error,
            )
            return False
        self._watches[account_id] = (folder, watch)
        _log.info("Watching local changes of %s in %s", account_id, folder)
        return True

    def unwatch(self, account_id: AccountId) -> None:
        current = self._watches.pop(account_id, None)
        if current is None:
            return
        if self._observer is not None:
            # Also fine once the folder itself was removed.
            self._observer.unschedule(current[1])
        with self._lock:
            self._pending.discard(account_id)
        _log.info("Stopped watching local changes of %s", account_id)

    def watching(self) -> list[AccountId]:
        return list(self._watches)

    def shutdown(self) -> None:
        """Stop watching everything and end watchdog's threads."""
        for account_id in list(self._watches):
            self.unwatch(account_id)
        if self._observer is not None:
            self._observer.stop()
            self._observer.join(timeout=5)
            self._observer = None

    def _running_observer(self) -> BaseObserver:
        if self._observer is None:
            self._observer = self._observer_factory()
            # Started before the first watch: schedule() then sets up
            # inotify at once, so a failure is raised to watch().
            self._observer.start()
        return self._observer

    def _notify(self, account_id: AccountId) -> None:
        """On watchdog's thread: hand the account over once."""
        with self._lock:
            if account_id in self._pending:
                return
            self._pending.add(account_id)
        self._relay.changed.emit(account_id)

    def _deliver(self, account_id: str) -> None:
        """On the Qt thread."""
        key = AccountId(account_id)
        with self._lock:
            if key not in self._pending:
                return  # unwatched meanwhile
            self._pending.discard(key)
        self._on_change(key)
