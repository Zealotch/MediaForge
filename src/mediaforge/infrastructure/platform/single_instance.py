"""Qt-native single-instance lock using QLocalServer / QLocalSocket."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger("mediaforge.infrastructure.platform.single_instance")

DEFAULT_SERVER_NAME = "MediaForge_v2_Instance"


class SingleInstanceGuard(QObject):
    """Ensures only one MediaForge process runs and forwards CLI/focus payloads."""

    message_received = Signal(str)

    def __init__(
        self,
        server_name: str = DEFAULT_SERVER_NAME,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._server_name = server_name
        self._server: QLocalServer | None = None

    @property
    def server_name(self) -> str:
        return self._server_name

    def try_acquire(self, payload: str = "FOCUS") -> bool:
        """Acquire primary lock or forward `payload` to the running primary instance.

        Returns True if this process is the primary instance, False otherwise.
        """
        probe = QLocalSocket(self)
        probe.connectToServer(self._server_name)
        if probe.waitForConnected(250):
            data = payload.encode("utf-8")
            probe.write(data)
            probe.flush()
            probe.waitForBytesWritten(250)
            probe.disconnectFromServer()
            logger.info("Forwarded payload to running instance via %s", self._server_name)
            return False

        # Clean up any stale socket left by a previous crash
        QLocalServer.removeServer(self._server_name)

        server = QLocalServer(self)
        if not server.listen(self._server_name):
            logger.warning(
                "Failed to listen on local server %s: %s",
                self._server_name,
                server.errorString(),
            )
            return True

        server.newConnection.connect(self._on_new_connection)
        self._server = server
        return True

    def _on_new_connection(self) -> None:
        if self._server is None:
            return
        while self._server.hasPendingConnections():
            client = self._server.nextPendingConnection()
            if client is None:
                continue
            client.waitForReadyRead(250)
            raw = bytes(client.readAll().data())
            client.disconnectFromServer()
            client.deleteLater()
            message = raw.decode("utf-8", errors="replace").strip() or "FOCUS"
            self.message_received.emit(message)

    def release(self) -> None:
        """Close the local server and remove the socket name."""
        if self._server is not None:
            self._server.close()
            self._server = None
            QLocalServer.removeServer(self._server_name)
