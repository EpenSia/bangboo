"""설정 창 '단축키' 탭: 전역 단축키 켜기, 동작마다 키 정하기, 등록 상태 보기."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox, QGridLayout, QHBoxLayout, QKeySequenceEdit, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from logic_core.hotkeys import ACTIONS, HotkeyError, parse_hotkey
from logic_core.settings import Settings


def _to_text(seq: QKeySequence) -> str:
    """Qt 표기('Ctrl+Alt+B', 'Meta+F9')의 첫 조합만."""
    text = seq.toString(QKeySequence.SequenceFormat.PortableText)
    return text.split(",")[0].strip()


class HotkeyTab(QWidget):
    hotkeys_changed = Signal()
    editing = Signal(bool)          # 탭이 보이는 동안 True → 단축키를 잠깐 꺼 둠

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        h = settings.hotkeys

        self.enabled = QCheckBox("전역 단축키 쓰기 (어느 프로그램에서든 키 하나로 방부 부르기)")
        self.enabled.setChecked(h.enabled)
        self.enabled.toggled.connect(self._save)
        self.copy = QCheckBox("요약·번역·다듬기 키를 누르면 선택한 글을 먼저 복사해 오기")
        self.copy.setToolTip("보던 창에서 Ctrl+C를 대신 눌러요. 명령 프롬프트·터미널에서는 누르지 않아요 "
                             "(거기서 Ctrl+C는 실행 중인 것을 멈추는 키라서). 선택한 글이 없으면 원래 복사해 둔 글을 써요.")
        self.copy.setChecked(h.copy_selection)
        self.copy.toggled.connect(self._save)

        grid = QGridLayout()
        grid.addWidget(QLabel("<b>동작</b>"), 0, 0)
        grid.addWidget(QLabel("<b>키</b>"), 0, 1)
        grid.addWidget(QLabel("<b>상태</b>"), 0, 3)
        self.edits: dict[str, QKeySequenceEdit] = {}
        self.states: dict[str, QLabel] = {}
        self.errors: dict[str, str] = {}
        for row, action in enumerate(ACTIONS, start=1):
            edit = QKeySequenceEdit(QKeySequence(h.keys.get(action.id, "")))
            if hasattr(edit, "setMaximumSequenceLength"):
                edit.setMaximumSequenceLength(1)
            edit.editingFinished.connect(self._save)
            clear = QPushButton("지우기")
            clear.setToolTip("이 동작은 단축키를 쓰지 않아요.")
            clear.clicked.connect(lambda *_, e=edit: (e.clear(), self._save()))
            state = QLabel()
            state.setWordWrap(True)
            state.setStyleSheet("color:#7a8a89")
            grid.addWidget(QLabel(action.label), row, 0)
            grid.addWidget(edit, row, 1)
            grid.addWidget(clear, row, 2)
            grid.addWidget(state, row, 3)
            self.edits[action.id] = edit
            self.states[action.id] = state
        grid.setColumnStretch(3, 1)

        defaults = QPushButton("기본값으로")
        defaults.clicked.connect(self._defaults)
        note = QLabel("키 칸을 누르고 원하는 조합(예: Ctrl+Alt+B)을 누르세요. Ctrl·Alt·Win 중 하나는 꼭 같이 눌러야 해요.\n"
                      "이 탭을 보는 동안은 단축키가 잠깐 꺼져 있어요. 오피스·게임과 겹치면 다른 조합으로 바꾸거나 '지우기' 하세요.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#7a8a89")
        bottom = QHBoxLayout()
        bottom.addWidget(note, 1)
        bottom.addWidget(defaults)

        layout = QVBoxLayout(self)
        layout.addWidget(self.enabled)
        layout.addWidget(self.copy)
        layout.addSpacing(6)
        layout.addLayout(grid)
        layout.addStretch()
        layout.addLayout(bottom)
        self._refresh_enabled()

    def _refresh_enabled(self) -> None:
        on = self.enabled.isChecked()
        self.copy.setEnabled(on)
        for edit in self.edits.values():
            edit.setEnabled(on)

    def _defaults(self) -> None:
        for action in ACTIONS:
            self.edits[action.id].setKeySequence(QKeySequence(action.default))
        self._save()

    def _save(self, *_args) -> None:
        self._refresh_enabled()
        h = self.settings.hotkeys
        h.enabled = self.enabled.isChecked()
        h.copy_selection = self.copy.isChecked()
        self.errors = {}
        for action in ACTIONS:
            text = _to_text(self.edits[action.id].keySequence())
            if text:
                try:
                    text = str(parse_hotkey(text))
                except HotkeyError as e:
                    self.errors[action.id] = str(e)
                    continue                         # 잘못된 키는 저장하지 않음 (예전 키 유지)
            h.keys[action.id] = text
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            self.errors = {a.id: f"설정을 저장하지 못했어요: {e}" for a in ACTIONS}
            return
        self.hotkeys_changed.emit()

    def set_status(self, status: dict[str, str]) -> None:
        for action_id, label in self.states.items():
            text = self.errors.get(action_id)
            label.setText(f"⚠ {text}" if text else status.get(action_id, ""))
            label.setStyleSheet("color:#C0392B" if (text or status.get(action_id, "").startswith("⚠")) else "color:#7a8a89")

    def showEvent(self, event) -> None:
        self.editing.emit(True)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self.editing.emit(False)
        super().hideEvent(event)
