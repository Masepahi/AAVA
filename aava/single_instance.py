"""Single-instance guard using a local named pipe (QLocalServer/QLocalSocket)."""
from __future__ import annotations

import logging
import os
from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

logger = logging.getLogger("aava.single_instance")

DEFAULT_SERVER_NAME = "AAVA_SingleInstance_v1"
_SHOW_MESSAGE = b"show"


def notify_existing_instance(name: str = DEFAULT_SERVER_NAME, timeout_ms: int = 500) -> bool:
    """Try to wake a running instance. Returns True if a pipe accepted the message."""
    socket = QLocalSocket()
    socket.connectToServer(name)
    if not socket.waitForConnected(timeout_ms):
        return False
    try:
        socket.write(_SHOW_MESSAGE)
        socket.flush()
        # In real use the server is another process whose event loop is already
        # running, so it drains the pipe and this completes almost immediately.
        socket.waitForBytesWritten(timeout_ms)
    finally:
        socket.disconnectFromServer()
    return True


class SingleInstanceServer(QObject):
    show_requested = Signal()

    def __init__(self, name: str = DEFAULT_SERVER_NAME, parent: QObject | None = None):
        super().__init__(parent)
        self.name = name
        self._clients: list[QLocalSocket] = []
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_new_connection)
        self._server.removeServer(name)  # clear a stale Unix socket or old pipe
        if not self._server.listen(name):
            logger.warning("single_instance_listen_failed", extra={
                "server": name, "error": self._server.errorString(),
            })
        else:
            logger.info("single_instance_listening", extra={"server": name})
        # Belt-and-braces poll: a very fast client can disconnect between Qt's
        # readyRead notification and our handler; draining on a timer makes sure
        # a complete "show" message is never lost on Windows named pipes.
        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(40)
        self._poll_timer.timeout.connect(self._drain_all)
        self._poll_timer.start()

    def _on_new_connection(self) -> None:
        while self._server.hasPendingConnections():
            sock = self._server.nextPendingConnection()
            if sock is None:
                continue
            self._clients.append(sock)
            sock.readyRead.connect(lambda s=sock: self._drain(s))
            sock.disconnected.connect(lambda s=sock: self._drop(s))
            self._drain(sock)

    def _drain(self, sock: QLocalSocket) -> None:
        try:
            data = bytes(sock.readAll())
        except RuntimeError:
            return
        if _SHOW_MESSAGE in data:
            logger.info("single_instance_show_requested")
            self.show_requested.emit()

    def _drain_all(self) -> None:
        for sock in list(self._clients):
            try:
                if sock.bytesAvailable() > 0:
                    self._drain(sock)
                if sock.state() == QLocalSocket.LocalSocketState.UnconnectedState and sock.bytesAvailable() == 0:
                    self._drop(sock)
            except RuntimeError:
                self._drop(sock)

    def _drop(self, sock: QLocalSocket) -> None:
        if sock in self._clients:
            self._clients.remove(sock)
        try:
            sock.deleteLater()
        except RuntimeError:
            pass

    def close(self) -> None:
        self._poll_timer.stop()
        for sock in list(self._clients):
            try:
                sock.abort()
                sock.deleteLater()
            except RuntimeError:
                pass
        self._clients.clear()
        self._server.close()
        self._server.removeServer(self.name)
