"""LLM 호출을 UI 스레드 밖에서 돌리기 위한 작업자와, 승인·알림 다리.

LLM 응답은 몇 초씩 걸리므로 UI 스레드에서 부르면 창이 멈춘다.
그래서 LogicCore.talk()는 별도 QThread의 TalkWorker가 실행한다.

승인(approve 등급 도구)은 작업자 스레드에서 요청되지만,
질문 창은 UI 스레드에서만 띄울 수 있다. ApprovalBridge가 그 사이를 이어 준다.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal, Slot


class TalkWorker(QObject):
    finished = Signal(object)   # Reply
    failed = Signal(str)

    def __init__(self, core):
        super().__init__()
        self.core = core

    @Slot(str)
    def run(self, text: str) -> None:
        try:
            reply = self.core.talk(text)
        except Exception as e:  # API 오류, 네트워크 끊김 등: 앱이 죽지 않게 UI로 전달
            self.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.finished.emit(reply)


class ApprovalBridge(QObject):
    """작업자 스레드 → UI 스레드로 '허락해도 될까요?'를 묻고 답을 기다린다."""

    ask = Signal(str)       # UI 스레드에서 질문 창을 띄우는 슬롯과 연결
    notice = Signal(str)    # 알림(notify 등급) 표시

    def __init__(self):
        super().__init__()
        self._event = threading.Event()
        self._answer = False

    # ── 작업자 스레드에서 호출됨 ──
    def approve(self, message: str) -> bool:
        self._event.clear()
        self._answer = False
        self.ask.emit(message)          # UI 스레드로 전달 (큐 연결)
        self._event.wait(timeout=120)   # 2분 동안 답이 없으면 거절로 처리
        return self._answer

    def notify(self, message: str) -> None:
        self.notice.emit(message)

    # ── UI 스레드에서 호출됨 ──
    def answer(self, allowed: bool) -> None:
        self._answer = allowed
        self._event.set()
