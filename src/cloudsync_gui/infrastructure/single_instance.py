"""One running copy of the application, when the user wants only one.

The first copy takes an exclusive lock (see :mod:`locks`) and listens on a
local socket next to it. A later copy that finds the lock held connects to
that socket, which asks the first copy to show its window, and then ends.
The lock, not the socket, decides who runs: the kernel frees it even after
a crash, so a stale socket file never keeps the application from starting.
"""

from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from cloudsync_gui.infrastructure.locations import application_directories
from cloudsync_gui.infrastructure.locks import Lock, try_lock
from cloudsync_gui.infrastructure.permissions import make_private_directory

LOCK_FILE_NAME = "instance.lock"
SOCKET_FILE_NAME = "instance.socket"
CONNECT_TIMEOUT_MS = 2000


def instance_directory() -> Path:
    """The private state directory, the same for every copy of this user."""
    return application_directories()[1]


class RunningInstance(QObject):
    """The copy that holds the lock; it is told when another one starts."""

    show_requested = Signal()
    """Emitted when a later copy asks for the window to be shown."""

    def __init__(
        self, lock: Lock, server: QLocalServer, parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._lock = lock
        self._server = server
        server.setParent(self)
        server.newConnection.connect(self._connected)

    def _connected(self) -> None:
        while (connection := self._server.nextPendingConnection()) is not None:
            connection.disconnectFromServer()
            connection.deleteLater()
            self.show_requested.emit()

    def release(self) -> None:
        """Stop listening and free the lock (ending the process does too)."""
        self._server.close()
        self._lock.release()


def claim_instance(
    directory: Path | None = None, parent: QObject | None = None
) -> RunningInstance | None:
    """Become the running copy; None if another copy already is.

    Raises:
        OSError: The directory, the lock or the socket could not be made.
    """
    directory = directory or instance_directory()
    make_private_directory(directory, private_from=directory)
    lock = try_lock(directory / LOCK_FILE_NAME)
    if lock is None:
        return None
    socket_path = str(directory / SOCKET_FILE_NAME)
    # Whoever left this socket has ended: the lock was free. (With access
    # options Qt also replaces it on its own; Qt's documentation asks for
    # this call, so it stays.)
    QLocalServer.removeServer(socket_path)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    if not server.listen(socket_path):
        message = server.errorString()
        lock.release()
        raise OSError(f"Cannot listen on {socket_path}: {message}")
    return RunningInstance(lock, server, parent)


def show_running_instance(directory: Path | None = None) -> bool:
    """Ask the running copy to show its window; False if it did not answer."""
    directory = directory or instance_directory()
    socket = QLocalSocket()
    socket.connectToServer(str(directory / SOCKET_FILE_NAME))
    if not socket.waitForConnected(CONNECT_TIMEOUT_MS):
        return False
    socket.disconnectFromServer()
    return True
