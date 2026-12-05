"""Noticing when the computer is online again (FR-04, D36).

Qt asks the desktop's network service (NetworkManager, or ConnMan, or GLib's
network monitor) whether the computer reaches the internet. Only the return
to "online" matters: a run that failed while offline can be retried then,
instead of waiting out its backoff. Without any of these services nothing
is reported, and failed runs are simply retried on their schedule.
"""

import logging
from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QNetworkInformation

_log = logging.getLogger(__name__)

Reachability = QNetworkInformation.Reachability


class NetworkWatcher(QObject):
    """Calls ``on_online`` each time the computer reaches the internet again."""

    def __init__(
        self, on_online: Callable[[], None], parent: QObject | None = None
    ) -> None:
        super().__init__(parent)
        self._on_online = on_online
        self._reachability = Reachability.Unknown
        if not QNetworkInformation.loadBackendByFeatures(
            QNetworkInformation.Feature.Reachability
        ):
            _log.info("No network information service: retries keep their schedule")
            return
        information = QNetworkInformation.instance()
        _log.info("Following the network through %s", information.backendName())
        self._reachability = information.reachability()
        information.reachabilityChanged.connect(self.on_reachability)

    @property
    def reachability(self) -> QNetworkInformation.Reachability:
        """What was last reported; Unknown without a network service."""
        return self._reachability

    def on_reachability(self, reachability: QNetworkInformation.Reachability) -> None:
        """Note what the network service reports; call back when online again."""
        was_online = self._reachability is Reachability.Online
        self._reachability = reachability
        if reachability is Reachability.Online and not was_online:
            _log.info("The computer is online again")
            self._on_online()
        elif reachability is not Reachability.Online and was_online:
            _log.info("The computer went offline (%s)", reachability.name)
