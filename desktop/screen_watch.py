"""화면 설명을 돕는 화면 쪽 부품.

- ForegroundTracker: 주인이 마지막으로 보던 창을 0.7초마다 기억해 둔다.
  방부 자신의 창, 작업 표시줄·바탕 화면·시작 메뉴 같은 Windows 껍데기 창은 빼고.
  방부에게 말을 거는 순간 그 창을 '고정'해 두고(freeze), 대답이 끝나면 푼다(release).
  → 대답을 기다리는 동안 다른 곳(작업 표시줄, 허락 창 …)을 눌러도 물어본 그 창을 찍는다.
- OwnWindowHider: 찍는 순간 방부의 창(설정 창 등)을 잠깐 투명하게 했다가 되돌린다.
  도구는 대화 스레드에서 돌고 창은 화면 스레드에서만 만질 수 있어서, 신호를 보내고 끝날 때까지 기다린다.
"""

from __future__ import annotations

import os
import threading
import time
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication

from logic_core.screen import WindowInfo, foreground_hwnd, is_user_window, window_info


class ForegroundTracker(QObject):
    def __init__(self, parent=None, interval_ms: int = 700):
        super().__init__(parent)
        self.last_hwnd = 0
        self.frozen_hwnd = 0             # 말을 건 순간의 창 (대답이 끝날 때까지 고정)
        self._own_pid = os.getpid()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(interval_ms)

    @Slot()
    def _tick(self) -> None:
        hwnd = foreground_hwnd()
        if hwnd and hwnd != self.last_hwnd and is_user_window(hwnd, self._own_pid):
            self.last_hwnd = hwnd

    def freeze(self) -> None:
        """방부에게 말을 건 순간: 지금까지 보던 창을 이번 대화의 '화면'으로 고정."""
        self._tick()
        self.frozen_hwnd = self.last_hwnd

    def release(self) -> None:
        self.frozen_hwnd = 0

    def last_window(self) -> WindowInfo | None:
        return window_info(self.frozen_hwnd or self.last_hwnd)


class OwnWindowHider(QObject):
    _request = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._done = threading.Event()
        self._saved: dict[int, tuple[Any, float]] = {}
        self._request.connect(self._apply)

    def run_hidden(self, fn: Callable[[], Any]) -> Any:
        """대화 스레드에서 부른다: 방부 창들을 투명하게 → fn() → 되돌리기."""
        self._done.clear()
        self._request.emit(True)
        self._done.wait(1.0)
        time.sleep(0.15)                 # 화면이 실제로 다시 그려질 때까지
        try:
            return fn()
        finally:
            self._done.clear()
            self._request.emit(False)
            self._done.wait(1.0)

    @Slot(bool)
    def _apply(self, hide: bool) -> None:
        if hide:
            self._saved = {}
            for w in QApplication.topLevelWidgets():
                if w.isVisible() and w.windowOpacity() > 0:
                    self._saved[id(w)] = (w, w.windowOpacity())
                    w.setWindowOpacity(0.0)
        else:
            for w, opacity in self._saved.values():
                w.setWindowOpacity(opacity)
            self._saved = {}
        self._done.set()
