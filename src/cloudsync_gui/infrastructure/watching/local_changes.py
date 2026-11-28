"""Watching account folders for local changes, with inotify (watchdog).

``QFileSystemWatcher`` was not enough: it reports neither a file edited in
place nor anything inside subfolders, unless every file and folder is
added by hand. watchdog's inotify observer watches a whole tree, folders
created later included.

watchdog delivers events on its own thread. They are reduced there to "this
account changed" and handed to the Qt event loop at most once until the
loop has taken them, so copying thousands of files does not flood it.

Each report also tells whether the change was surely the user's. rclone
writes local files only as ``<name>.<hash>.partial`` renamed at the end
(besides deleting files), so writing or renaming an ordinary file is
never its doing; a deletion may be either (checked with rclone v1.76.0,
copy and bisync). A file merely *appearing* is not enough either: watchdog
reports the files it finds in a folder just created, and rclone may have
renamed its download there before that folder was watched. A user writing
a file always also modifies and closes it.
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


_USER_ONLY_EVENTS = (
    FileModifiedEvent,
    FileClosedEvent,
    FileAttribEvent,
    FileMovedEvent,
    DirMovedEvent,
)
"""Of an ordinary (not ``.partial``) path: never the engine's doing."""


def _surely_by_user(event: FileSystemEvent) -> bool:
    return (
        isinstance(event, _USER_ONLY_EVENTS)
        and not event.is_synthetic
        and not _is_engine_temporary(event.src_path)
    )


class _AccountHandler(FileSystemEventHandler):
    def __init__(
        self, account_id: AccountId, notify: Callable[[AccountId, bool], None]
    ):
        self._account_id = account_id
        self._notify = notify

    def dispatch(self, event: FileSystemEvent) -> None:
        if isinstance(event, EventsLostEvent):
            self._notify(self._account_id, False)
            return
        if _is_engine_temporary(event.src_path) and (
            not event.dest_path or _is_engine_temporary(event.dest_path)
        ):
            return
        self._notify(self._account_id, _surely_by_user(event))


class WatchdogChangeMonitor:
    """A :class:`~cloudsync_gui.application.scheduling.LocalChangeWatcher`.

    Create it on the Qt thread; ``on_change(account_id, surely_by_user)``
    is called there, for the account whose folder changed; when several
    changes are reported at once, ``surely_by_user`` is true if any of them
    was. Call :meth:`shutdown` before quitting.
    """

    def __init__(
        self,
        on_change: Callable[[AccountId, bool], None],
        *,
        observer_factory: Callable[[], BaseObserver] = Observer,
    ) -> None:
        self._on_change = on_change
        self._observer_factory = observer_factory
        self._observer: BaseObserver | None = None
        self._watches: dict[AccountId, tuple[Path, ObservedWatch]] = {}
        self._lock = threading.Lock()
        self._pending: dict[AccountId, bool] = {}
        """Accounts handed to the Qt thread but not delivered yet, and
        whether a change among them was surely the user's."""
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
            self._pending.pop(account_id, None)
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

    def _notify(self, account_id: AccountId, surely_by_user: bool) -> None:
        """On watchdog's thread: hand the account over once."""
        with self._lock:
            if account_id in self._pending:
                self._pending[account_id] |= surely_by_user
                return
            self._pending[account_id] = surely_by_user
        self._relay.changed.emit(account_id)

    def _deliver(self, account_id: str) -> None:
        """On the Qt thread."""
        key = AccountId(account_id)
        with self._lock:
            if key not in self._pending:
                return  # unwatched meanwhile
            surely_by_user = self._pending.pop(key)
        self._on_change(key, surely_by_user)
