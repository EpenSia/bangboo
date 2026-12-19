"""LLM 호출을 UI 스레드 밖에서 돌리기 위한 작업자와, 승인·알림 다리.

LLM 응답은 몇 초씩 걸리므로 UI 스레드에서 부르면 창이 멈춘다.
그래서 LogicCore.talk()는 별도 QThread의 TalkWorker가 실행한다.

승인(approve 등급 도구)은 작업자 스레드에서 요청되지만,
질문 창은 UI 스레드에서만 띄울 수 있다. ApprovalBridge가 그 사이를 이어 준다.
"""

from __future__ import annotations

import threading

from PySide6.QtCore import QObject, Signal, Slot

from logic_core.attachments import describe, load_attachments


class TalkWorker(QObject):
    finished = Signal(object)   # Reply
    failed = Signal(str)
    attached = Signal(str, list)      # (보낸 파일 요약, 못 읽은 이유들) → 대화 기록에 남김
    attach_failed = Signal(str)       # 붙인 파일을 하나도 못 읽음 → 대화하지 않고 이유만 알림

    def __init__(self, core):
        super().__init__()
        self.core = core

    @Slot(str, object)
    def run(self, text: str, files: list | None = None) -> None:
        attachments = []
        if files:   # PDF 읽기 등은 몇 초 걸릴 수 있어서 화면 스레드가 아닌 여기서 읽음
            try:
                attachments, problems = load_attachments(list(files))
            except Exception as e:      # 예상 못 한 읽기 오류도 앱이 죽지 않게
                attachments, problems = [], [f"파일을 읽다가 문제가 생겼어요 ({type(e).__name__})."]
            self.attached.emit(describe(attachments), problems)
            if not attachments:
                self.attach_failed.emit("\n".join(problems) or "붙인 파일을 읽지 못했어요.")
                return
        try:
            reply = self.core.talk(text, attachments=attachments)
        except Exception as e:  # API 오류, 네트워크 끊김 등: 앱이 죽지 않게 UI로 전달
            self.failed.emit(f"{type(e).__name__}: {e}")
        else:
            self.finished.emit(reply)


class ApprovalBridge(QObject):
    """작업자 스레드 → UI 스레드로 '허락해도 될까요?'를 묻고 답을 기다린다."""

    ask = Signal(str)       # UI 스레드에서 질문 창을 띄우는 슬롯과 연결
    notice = Signal(str)    # 알림(notify 등급) 표시
    ask_sites = Signal(object)   # 검색할 사이트 확인 창 (list[dict]) → answer_sites로 답
    ask_many = Signal(object)    # 여러 개 한 번에 허락받기 (list[str]) → answer_many로 답

    def __init__(self):
        super().__init__()
        self._event = threading.Event()
        self._answer = False
        self._sites_event = threading.Event()
        self._sites: list[str] | None = None
        self._many_event = threading.Event()
        self._many = None

    # ── 작업자 스레드에서 호출됨 ──
    def approve(self, message: str) -> bool:
        self._event.clear()
        self._answer = False
        self.ask.emit(message)          # UI 스레드로 전달 (큐 연결)
        self._event.wait(timeout=120)   # 2분 동안 답이 없으면 거절로 처리
        return self._answer

    def approve_many(self, messages: list[str]):
        """목록 창으로 한 번에 묻기 → BatchAnswer, 닫거나 5분 동안 답이 없으면 None (모두 거절)."""
        self._many_event.clear()
        self._many = None
        self.ask_many.emit(list(messages))
        self._many_event.wait(timeout=300)
        return self._many

    def notify(self, message: str) -> None:
        self.notice.emit(message)

    def confirm_sites(self, proposals: list[dict]) -> list[str] | None:
        """'이 사이트들에서 찾을까요?' — 주인이 고친 주소 목록, 취소하면 None (2분 무응답도 취소)."""
        self._sites_event.clear()
        self._sites = None
        self.ask_sites.emit(proposals)
        self._sites_event.wait(timeout=120)
        return self._sites

    # ── UI 스레드에서 호출됨 ──
    def answer(self, allowed: bool) -> None:
        self._answer = allowed
        self._event.set()

    def answer_many(self, answer) -> None:
        self._many = answer
        self._many_event.set()

    def answer_sites(self, urls: list[str] | None) -> None:
        self._sites = urls
        self._sites_event.set()
