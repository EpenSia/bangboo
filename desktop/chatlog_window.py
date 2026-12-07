"""대화 기록 창: 방부를 켠 뒤 오간 말 (끄면 사라짐). 말풍선을 놓쳤을 때 다시 보기."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from desktop import theme
from desktop.theme_apply import hazard_strip
from logic_core.chatlog import ChatLog, LogEntry

HIDDEN_WHEN_SIMPLE = {"tool", "approval"}


class _Relay(QObject):
    """기록이 늘어나면 (어느 스레드에서든) 화면 스레드로 알림."""
    added = Signal(object)


class ChatLogWindow(QWidget):
    def __init__(self, log: ChatLog, name: callable):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.setObjectName("ChatLogWindow")
        self.log = log
        self.name = name                    # 지금 캐릭터 이름 (설정에서 바뀔 수 있어서 함수로)
        self.setWindowTitle("방부 대화 기록 — 끄면 사라져요")
        self.resize(520, 620)

        self.hazard = hazard_strip(self)

        self.search = QLineEdit()
        self.search.setPlaceholderText("찾기")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.render)
        self.detail = QCheckBox("한 일·허락도 보기")
        self.detail.setChecked(True)
        self.detail.toggled.connect(self.render)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.detail)

        self.view = QTextBrowser()
        self.view.setOpenLinks(False)

        self.info = QLabel()
        self.info.setStyleSheet(f"color:{theme.current().quiet}")
        copy = QPushButton("전부 복사")
        copy.clicked.connect(self._copy)
        clear = QPushButton("지우기")
        clear.clicked.connect(self._clear)
        bottom = QHBoxLayout()
        bottom.addWidget(self.info, 1)
        bottom.addWidget(copy)
        bottom.addWidget(clear)

        layout = QVBoxLayout(self)
        layout.addWidget(self.hazard)
        layout.addLayout(top)
        layout.addWidget(self.view, 1)
        layout.addLayout(bottom)

        self._relay = _Relay(self)
        self._relay.added.connect(self._on_added)
        log.listeners.append(self._relay.added.emit)
        self.render()

    def _visible(self, e: LogEntry) -> bool:
        if not self.detail.isChecked() and e.kind in HIDDEN_WHEN_SIMPLE:
            return False
        q = self.search.text().strip().lower()
        return not q or q in e.text.lower()

    def render(self, *_args) -> None:
        q = self.search.text().strip()
        items = [e for e in self.log.entries(q) if self._visible(e)]
        quiet = theme.current().quiet
        if items:
            self.view.setHtml("".join(ChatLog.entry_html(e, self.name(), theme.current().chat_colors) for e in items))
        elif not self.log.entries(q):
            msg = "찾는 말이 없어요." if q else "아직 오간 말이 없어요. 이 기록은 방부를 끄면 사라져요."
            self.view.setHtml(f"<p style='color:{quiet}'>{msg}</p>")
        else:
            self.view.setHtml(f"<p style='color:{quiet}'>보이는 말이 없어요.</p>")
        self._scroll_end()
        self._update_info()

    def _on_added(self, entry: LogEntry) -> None:
        if not self.isVisible() or not self._visible(entry):
            self._update_info()
            return
        bar = self.view.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        if len(self.log) == 1 or self.view.toPlainText().startswith(("아직", "찾는", "보이는")):
            self.render()
            return
        self.view.append(ChatLog.entry_html(entry, self.name(), theme.current().chat_colors))
        if at_end:                       # 위로 올려서 읽는 중이면 끌어내리지 않음
            self._scroll_end()
        self._update_info()

    def _scroll_end(self) -> None:
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _update_info(self) -> None:
        self.info.setText(f"{len(self.log)}개 · {self.log.started:%H:%M}부터 (최근 500개까지, 파일로 남지 않아요)")

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText(self.log.to_text(self.name()))
        self.info.setText("전부 복사했어요. 붙여 넣을 곳에 Ctrl+V 하세요.")

    def _clear(self) -> None:
        self.log.clear()
        self.render()

    def showEvent(self, event) -> None:
        self.hazard.setVisible(theme.current().id == "retro")
        self.info.setStyleSheet(f"color:{theme.current().quiet}")
        self.render()
        super().showEvent(event)