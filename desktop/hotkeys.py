"""전역 단축키 ↔ Qt 연결.

등록·대기는 logic_core.hotkeys.HotkeyThread(전용 스레드)가 하고, 눌리면 여기서 신호로 화면 스레드에 넘긴다.
'선택한 글 복사'처럼 잠깐 기다려야 하는 일은 단축키 스레드에서 끝낸 뒤 넘긴다 (화면이 멈추지 않게).
"""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Signal

from logic_core.browser import process_path
from logic_core.hotkeys import ACTION_BY_ID, HotkeySettings, HotkeyThread, copy_selection, is_terminal, plan
from logic_core.screen import foreground_hwnd, window_class, window_pid


def can_copy_from_foreground() -> bool:
    """보고 있는 창에서 Ctrl+C를 눌러도 되는가: 방부 자신·터미널(Ctrl+C = 멈추기)은 안 됨."""
    hwnd = foreground_hwnd()
    if not hwnd:
        return False
    pid = window_pid(hwnd)
    if pid == os.getpid():
        return False
    return not is_terminal(window_class(hwnd), process_path(pid))


class HotkeyController(QObject):
    triggered = Signal(str, str)     # (동작 id, 복사 결과: ""/copied/unchanged/skipped/busy)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.thread = HotkeyThread(self._on_press)
        self.settings = HotkeySettings()
        self.problems: dict[str, str] = {}
        self.suspended = False
        self._tried: dict = {}           # 마지막으로 실제 등록해 본 키 (상태 글을 믿을 수 있는지)

    def apply(self, settings: HotkeySettings) -> None:
        self.settings = settings
        keys, self.problems = plan(settings) if settings.enabled else ({}, {})
        if self.suspended:
            return
        self._tried = dict(keys)
        self.thread.start(keys)

    def suspend(self, on: bool) -> None:
        """설정 창에서 키를 고르는 동안에는 잠깐 꺼 둠 (누른 키가 방부 동작으로 새지 않게)."""
        if on == self.suspended:
            return
        self.suspended = on
        if on:
            self.thread.stop()
        else:
            self.apply(self.settings)

    def status(self) -> dict[str, str]:
        """동작별 상태 글 (설정 탭에 보여 줌)."""
        out = {}
        for action_id in ACTION_BY_ID:
            text = self.settings.keys.get(action_id, "").strip()
            if not self.settings.enabled:
                out[action_id] = "꺼짐"
            elif not text:
                out[action_id] = "안 씀"
            elif action_id in self.problems:
                out[action_id] = "⚠ " + self.problems[action_id]
            elif self.suspended and plan(self.settings)[0].get(action_id) != self._tried.get(action_id):
                out[action_id] = "이 탭을 나가면 켜져요"
            elif action_id in self.thread.failed:
                out[action_id] = "⚠ " + self.thread.failed[action_id]
            elif action_id in self.thread.registered:
                out[action_id] = "✔ 쓰는 중" + (" (이 탭을 보는 동안은 잠깐 쉼)" if self.suspended else "")
            else:
                out[action_id] = "준비 중"
        return out

    def stop(self) -> None:
        self.thread.stop()

    def _on_press(self, action_id: str) -> None:       # 단축키 스레드
        result = ""
        action = ACTION_BY_ID.get(action_id)
        if action and action.copies_selection and self.settings.copy_selection:
            try:
                result = copy_selection(can_copy_from_foreground)
            except Exception:
                result = "unchanged"
        self.triggered.emit(action_id, result)
