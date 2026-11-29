"""방부는 하나만: 이미 켜져 있으면 새로 켜지 않고, 켜져 있는 방부를 앞으로 불러낸다.

QLocalServer(이름 붙은 파이프)를 쓴다. 먼저 켜진 방부가 서버를 열고,
나중에 켜진 쪽은 접속해서 "show"를 보내고 스스로 종료한다.
"""

from __future__ import annotations

from typing import Callable

from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER_NAME = "bangboo-butler-single-instance"


def notify_running_instance() -> bool:
    """이미 켜진 방부가 있으면 '앞으로 나와' 신호를 보내고 True."""
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(500):
        return False
    socket.write(b"show")
    socket.flush()
    socket.waitForBytesWritten(500)
    socket.disconnectFromServer()
    return True


class SingleInstanceServer:
    def __init__(self, on_show: Callable[[], None]):
        self.on_show = on_show
        self.server = QLocalServer()
        QLocalServer.removeServer(SERVER_NAME)   # 예전에 비정상 종료돼 남은 이름 정리
        self.server.listen(SERVER_NAME)
        self.server.newConnection.connect(self._on_connection)

    def _on_connection(self) -> None:
        socket = self.server.nextPendingConnection()
        if socket is None:
            return
        socket.waitForReadyRead(500)
        if bytes(socket.readAll()).strip() == b"show":
            self.on_show()
        socket.disconnectFromServer()
