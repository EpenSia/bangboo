"""대화 기록 (휘발성): 방부를 켠 뒤 오간 말을 메모리에만 담아 두고, 끄면 사라진다.

- 말풍선이 금방 사라져서 놓친 말을 다시 보기 위한 것. 파일·로그에는 절대 쓰지 않는다.
- 너무 커지지 않게 최근 MAX_ENTRIES개만, 한 줄은 MAX_TEXT글자까지.
- 대화 스레드·화면 스레드가 함께 쓰므로 잠금.
"""

from __future__ import annotations

import html
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Callable

MAX_ENTRIES = 500
MAX_TEXT = 4000

# 누가 말했는지: (표시 이름, 색)
KINDS = {
    "user": ("나", "#1f5fa8"),
    "bangboo": ("방부", "#2F5E5A"),
    "notice": ("알림", "#8a6d1f"),
    "tool": ("한 일", "#7a8a89"),
    "approval": ("허락", "#8e44ad"),
    "error": ("오류", "#C0392B"),
}


@dataclass
class LogEntry:
    time: datetime
    kind: str
    text: str


class ChatLog:
    def __init__(self, now: Callable[[], datetime] = datetime.now, max_entries: int = MAX_ENTRIES):
        self.now = now
        self._entries: deque[LogEntry] = deque(maxlen=max_entries)
        self._lock = threading.Lock()
        self.started = now()
        self.listeners: list[Callable[[LogEntry], None]] = []

    def add(self, kind: str, text: str) -> LogEntry | None:
        text = (text or "").strip()
        if not text:
            return None
        if len(text) > MAX_TEXT:
            text = text[:MAX_TEXT] + "…"
        entry = LogEntry(self.now(), kind if kind in KINDS else "notice", text)
        with self._lock:
            self._entries.append(entry)
        for listener in list(self.listeners):
            try:
                listener(entry)
            except Exception:
                pass
        return entry

    def entries(self, query: str = "") -> list[LogEntry]:
        with self._lock:
            items = list(self._entries)
        if query:
            q = query.lower()
            items = [e for e in items if q in e.text.lower()]
        return items

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    # ── 보여 주기 ─────────────────────────────────────────
    @staticmethod
    def entry_html(e: LogEntry, name: str = "방부", colors: dict | None = None) -> str:
        """colors: 테마별 색 {종류: 색, 'time': 시각 색} (없으면 밝은 배경용 기본색)."""
        colors = colors or {}
        label, color = KINDS.get(e.kind, KINDS["notice"])
        color = colors.get(e.kind, color)
        if e.kind == "bangboo":
            label = name
        body = html.escape(e.text).replace("\n", "<br>")
        dim = e.kind in ("tool", "approval")
        style = f"color:{colors.get('tool', '#7a8a89')};" if dim else ""
        return (f"<p style='margin:4px 0;{style}'><span style='color:{colors.get('time', '#9aa5a4')}'>{e.time:%H:%M:%S}</span> "
                f"<b style='color:{color}'>{html.escape(label)}</b> {body}</p>")

    def to_html(self, query: str = "", name: str = "방부") -> str:
        items = self.entries(query)
        if not items:
            return ("<p style='color:#7a8a89'>찾는 말이 없어요.</p>" if query else
                    "<p style='color:#7a8a89'>아직 오간 말이 없어요. 이 기록은 방부를 끄면 사라져요.</p>")
        return "".join(self.entry_html(e, name) for e in items)

    def to_text(self, name: str = "방부") -> str:
        lines = []
        for e in self.entries():
            label = name if e.kind == "bangboo" else KINDS.get(e.kind, KINDS["notice"])[0]
            lines.append(f"[{e.time:%H:%M:%S}] {label}: {e.text}")
        return "\n".join(lines)
