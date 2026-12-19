"""대화 기록 창: 방부를 켠 뒤 오간 말 (끄면 사라짐). 말풍선을 놓쳤을 때 다시 보기."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication, QTextCursor
from PySide6.QtWidgets import (
    QCheckBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from desktop import theme
from desktop.theme_apply import hazard_strip
from desktop.character import dropped_local_files
from desktop.ui_logic import (
    COMPOSE_PLACEHOLDER, InputHistory, attach_label, attach_placeholder, compose_height, compose_history_key,
    compose_outgoing,
)
from logic_core.chatlog import ChatLog, LogEntry

HIDDEN_WHEN_SIMPLE = {"tool", "approval"}


class _Relay(QObject):
    """기록이 늘어나면 (어느 스레드에서든) 화면 스레드로 알림."""
    added = Signal(object)


class ComposeBox(QPlainTextEdit):
    """여러 줄 입력칸: Enter 보내기, Shift+Enter 줄바꿈, 첫/마지막 줄에서 ↑↓는 예전 입력. 쓴 만큼 높이가 자람."""

    submit_requested = Signal()
    backspace_on_empty = Signal()   # 빈 칸에서 Backspace → 붙인 파일 빼기
    files_dropped = Signal(list)    # 입력칸에 파일을 놓으면 경로 글자 대신 '붙이기'로

    def __init__(self, history: InputHistory | None):
        super().__init__()
        self.history = history
        self.setPlaceholderText(COMPOSE_PLACEHOLDER)
        self.setTabChangesFocus(True)                   # Tab은 '보내기' 버튼으로
        self.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.document().contentsChanged.connect(self._fit)
        self._fit()

    def _fit(self) -> None:
        # 일반 글 문서는 높이를 '줄 수'로 알려 줌 (자동 줄바꿈된 줄까지 셈)
        lines = max(int(self.document().size().height()), self.document().blockCount())
        margins = self.contentsMargins()
        padding = margins.top() + margins.bottom() + int(self.document().documentMargin() * 2) + 2
        self.setFixedHeight(compose_height(lines, self.fontMetrics().lineSpacing(), padding))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()                                     # 창 폭이 바뀌면 줄바꿈 수도 바뀜

    def _set_text(self, text: str) -> None:
        self.setPlainText(text)
        self.moveCursor(QTextCursor.MoveOperation.End)

    def dragEnterEvent(self, event) -> None:
        if dropped_local_files(event):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)    # 글자 끌어 넣기는 평소대로

    def dragMoveEvent(self, event) -> None:
        if dropped_local_files(event):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        paths = dropped_local_files(event)
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
        else:
            super().dropEvent(event)

    def keyPressEvent(self, event) -> None:
        key, mods = event.key(), event.modifiers()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if mods & Qt.KeyboardModifier.ShiftModifier:
                self.insertPlainText("\n")             # 소프트 줄바꿈(U+2028) 대신 진짜 줄바꿈
            else:
                self.submit_requested.emit()
            return
        if self.history is not None and key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not mods:
            up = key == Qt.Key.Key_Up
            if compose_history_key(self.toPlainText(), self.textCursor().position(), up):
                text = self.toPlainText()
                self._set_text(self.history.previous(text) if up else self.history.next(text))
                return
        if key == Qt.Key.Key_Backspace and not self.toPlainText():
            self.backspace_on_empty.emit()
            return
        super().keyPressEvent(event)


class ChatLogWindow(QWidget):
    message_sent = Signal(str)   # 아래 입력칸에서 보낸 말 (방부 대화창에서 보낸 것과 똑같이 처리)
    files_dropped = Signal(list)       # 끌어다 놓은 파일 경로들
    attachments_cleared = Signal()     # 붙인 파일 빼기

    def __init__(self, log: ChatLog, name: callable, history: InputHistory | None = None):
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

        self.busy = False
        self.attach_names: list[str] = []
        self.setAcceptDrops(True)
        self.compose = ComposeBox(history)
        self.compose.submit_requested.connect(self._send)
        self.compose.backspace_on_empty.connect(self._clear_attachments)
        self.compose.files_dropped.connect(self.files_dropped.emit)
        self.view.setAcceptDrops(False)       # 기록·찾기 칸에 놓아도 창이 받아서 '붙이기'로
        self.view.viewport().setAcceptDrops(False)
        self.search.setAcceptDrops(False)
        self.attach_info = QLabel()
        self.attach_info.setWordWrap(True)
        self.attach_clear = QPushButton("빼기")
        self.attach_clear.clicked.connect(self._clear_attachments)
        attach_row = QHBoxLayout()
        attach_row.addWidget(self.attach_info, 1)
        attach_row.addWidget(self.attach_clear)
        self.attach_row = QWidget()
        self.attach_row.setLayout(attach_row)
        attach_row.setContentsMargins(0, 0, 0, 0)
        self.attach_row.hide()
        self.send_button = QPushButton("보내기")
        self.send_button.clicked.connect(self._send)
        compose_row = QHBoxLayout()
        compose_row.addWidget(self.compose, 1)
        compose_row.addWidget(self.send_button, 0, Qt.AlignmentFlag.AlignBottom)

        layout = QVBoxLayout(self)
        layout.addWidget(self.hazard)
        layout.addLayout(top)
        layout.addWidget(self.view, 1)
        layout.addWidget(self.attach_row)
        layout.addLayout(compose_row)
        layout.addLayout(bottom)

        self._relay = _Relay(self)
        self._relay.added.connect(self._on_added)
        log.listeners.append(self._relay.added.emit)
        self.render()

    def set_busy(self, busy: bool) -> None:
        """방부가 대답을 만드는 중이면 보내기만 막음 (쓰는 건 계속 가능)."""
        self.busy = busy
        self.send_button.setEnabled(not busy)
        self.send_button.setText("생각 중…" if busy else "보내기")

    # ── 파일 끌어다 놓기 ──────────────────────────────────
    def set_attachments(self, names: list[str]) -> None:
        self.attach_names = list(names)
        self.attach_row.setVisible(bool(names))
        self.attach_info.setText(f"{attach_label(names)} — 할 일을 쓰거나, 비워 두고 Enter면 요약해요" if names else "")
        self.attach_info.setToolTip("\n".join(names))
        self.compose.setPlaceholderText(attach_placeholder(names, COMPOSE_PLACEHOLDER))

    def _clear_attachments(self) -> None:
        if self.attach_names:
            self.attachments_cleared.emit()

    def dragEnterEvent(self, event) -> None:
        if dropped_local_files(event):
            event.acceptProposedAction()
            self.info.setText("놓으면 파일을 붙여 둘게요. 그다음 할 일을 써 주세요.")

    def dropEvent(self, event) -> None:
        paths = dropped_local_files(event)
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
            self.compose.setFocus()

    def _send(self) -> None:
        text = compose_outgoing(self.compose.toPlainText())
        if not text and not self.attach_names:
            return
        if self.busy:
            self.info.setText("방부가 앞의 말에 대답하는 중이에요. 끝나면 보내 주세요 (쓴 글은 그대로 있어요).")
            return
        if text and self.compose.history is not None:
            self.compose.history.add(text)
        self.compose.clear()
        if self.search.text():                 # 찾기 중이면 방금 보낸 말이 안 보이니 풀어 줌
            self.search.clear()
        self.message_sent.emit(text)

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
        self.compose.setFocus()
        super().showEvent(event)