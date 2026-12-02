"""설정 창 '기억' 탭: 방부가 기억하는 사실·일을 보고, 고치고, 지운다."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QDialogButtonBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
    QWidget,
)

from logic_core.memory_admin import MAX_EPISODE, MAX_KEY, MAX_VALUE, MemoryEditor

STARS = "★★★★★"


def _table(headers: list[str], stretch: int) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setWordWrap(True)
    header = t.horizontalHeader()
    for i in range(len(headers)):
        mode = QHeaderView.ResizeMode.Stretch if i == stretch else QHeaderView.ResizeMode.ResizeToContents
        header.setSectionResizeMode(i, mode)
    return t


def _item(text: str, data=None) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setToolTip(text)
    if data is not None:
        item.setData(Qt.ItemDataRole.UserRole, data)
    return item


class FactDialog(QDialog):
    def __init__(self, parent, key: str = "", value: str = ""):
        super().__init__(parent)
        self.setWindowTitle("사실 고치기" if key else "사실 추가")
        self.key = QLineEdit(key)
        self.key.setMaxLength(MAX_KEY)
        self.key.setPlaceholderText("예: 이름, 좋아하는 음식, 근황")
        self.value = QLineEdit(value)
        self.value.setMaxLength(MAX_VALUE)
        self.value.setPlaceholderText("예: 민준, 떡볶이, 이직 준비 중")
        form = QFormLayout(self)
        form.addRow("항목", self.key)
        form.addRow("내용", self.value)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.setMinimumWidth(420)


class EpisodeDialog(QDialog):
    def __init__(self, parent, text: str = "", importance: int = 3, editing: bool = False):
        super().__init__(parent)
        self.setWindowTitle("일 고치기" if editing else "일 추가")
        self.text = QPlainTextEdit(text)
        self.text.setPlaceholderText("예: 주인이 12월 3일에 면접을 봤다")
        self.text.setFixedHeight(90)
        self.importance = QSpinBox()
        self.importance.setRange(1, 5)
        self.importance.setValue(importance)
        self.importance.setSuffix("  (1 사소함 ~ 5 아주 중요)")
        form = QFormLayout(self)
        form.addRow("내용", self.text)
        form.addRow("중요도", self.importance)
        hint = QLabel(f"{MAX_EPISODE}글자까지. '일'은 관련된 대화에서만 떠올려요.\n"
                      "생일·이름처럼 늘 알아야 하는 건 위의 '사실'에 넣으면 항상 기억해요.")
        hint.setStyleSheet("color:#7a8a89")
        form.addRow("", hint)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.setMinimumWidth(460)


class MemoryTab(QWidget):
    memory_changed = Signal()

    def __init__(self, editor: MemoryEditor):
        super().__init__()
        self.editor = editor

        self.search = QLineEdit()
        self.search.setPlaceholderText("기억 검색 (항목·내용)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.reload)
        self.count = QLabel()
        self.count.setStyleSheet("color:#7a8a89")
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.count)

        # 사실
        self.facts = _table(["항목", "내용", "바뀐 때"], stretch=1)
        self.facts.doubleClicked.connect(lambda *_: self._edit_fact())
        fact_box = QGroupBox("주인에 대해 아는 것 (사실 — 대화할 때마다 늘 기억해요)")
        fl = QVBoxLayout(fact_box)
        fl.addWidget(self.facts)
        fl.addLayout(self._buttons(self._add_fact, self._edit_fact, self._delete_facts))

        # 일
        self.episodes = _table(["날짜", "중요도", "내용"], stretch=2)
        self.episodes.doubleClicked.connect(lambda *_: self._edit_episode())
        ep_box = QGroupBox("기억하는 일 (최근 것부터 — 관련된 대화에서 떠올려요)")
        el = QVBoxLayout(ep_box)
        el.addWidget(self.episodes)
        el.addLayout(self._buttons(self._add_episode, self._edit_episode, self._delete_episodes))

        forget_talk = QPushButton("지금 대화 흐름 잊기")
        forget_talk.setToolTip("최근 몇 마디의 대화 맥락만 비워요. 위의 기억은 그대로예요.")
        forget_talk.clicked.connect(self._forget_talk)
        clear = QPushButton("기억 전부 지우기")
        clear.setStyleSheet("color:#C0392B")
        clear.clicked.connect(self._clear_all)
        note = QLabel("방부는 대화하면서 스스로 기억을 더해요. \"그거 잊어줘\"라고 말해도 지울 수 있어요. "
                      "기억은 이 PC의 data\\memory 폴더에만 저장돼요.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#7a8a89")
        bottom = QHBoxLayout()
        bottom.addWidget(forget_talk)
        bottom.addStretch()
        bottom.addWidget(clear)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(fact_box, 2)
        layout.addWidget(ep_box, 3)
        layout.addWidget(note)
        layout.addLayout(bottom)
        self.reload()

    @staticmethod
    def _buttons(add, edit, delete) -> QHBoxLayout:
        row = QHBoxLayout()
        row.addStretch()
        for label, fn in (("추가", add), ("고치기", edit), ("지우기", delete)):
            b = QPushButton(label)
            b.clicked.connect(lambda *_, f=fn: f())
            row.addWidget(b)
        return row

    def showEvent(self, event) -> None:
        self.reload()
        super().showEvent(event)

    def reload(self, *_args) -> None:
        query = self.search.text().strip()
        facts = self.editor.facts(query)
        self.facts.setRowCount(len(facts))
        for i, r in enumerate(facts):
            self.facts.setItem(i, 0, _item(r.key, r.key))
            self.facts.setItem(i, 1, _item(r.value))
            self.facts.setItem(i, 2, _item(r.updated_at))
        episodes = self.editor.episodes(query)
        self.episodes.setRowCount(len(episodes))
        for i, r in enumerate(episodes):
            self.episodes.setItem(i, 0, _item(f"{r.created_at:%Y-%m-%d}", r.id))
            self.episodes.setItem(i, 1, _item(STARS[:r.importance], r.importance))
            self.episodes.setItem(i, 2, _item(r.text))
        self.facts.resizeRowsToContents()
        self.episodes.resizeRowsToContents()
        nf, ne = self.editor.counts()
        shown = f" (검색 결과 {len(facts) + len(episodes)}개)" if query else ""
        self.count.setText(f"사실 {nf}개 · 일 {ne}개{shown}")

    def _selected(self, table: QTableWidget) -> list[int]:
        return sorted({i.row() for i in table.selectedIndexes()})

    def _changed(self) -> None:
        self.reload()
        self.memory_changed.emit()

    def _try(self, fn) -> bool:
        try:
            fn()
        except ValueError as e:
            QMessageBox.warning(self, "방부", str(e))
            return False
        except OSError as e:
            QMessageBox.warning(self, "방부", f"기억을 저장하지 못했어요: {e}")
            return False
        self._changed()
        return True

    # ── 사실 ──────────────────────────────────────────────
    def _add_fact(self) -> None:
        dlg = FactDialog(self)
        while dlg.exec():
            if self._try(lambda: self.editor.save_fact(dlg.key.text(), dlg.value.text())):
                return

    def _edit_fact(self) -> None:
        rows = self._selected(self.facts)
        if len(rows) != 1:
            QMessageBox.information(self, "방부", "고칠 사실을 하나 골라 주세요.")
            return
        old = self.facts.item(rows[0], 0).data(Qt.ItemDataRole.UserRole)
        dlg = FactDialog(self, old, self.facts.item(rows[0], 1).text())
        while dlg.exec():
            if self._try(lambda: self.editor.save_fact(dlg.key.text(), dlg.value.text(), old_key=old)):
                return

    def _delete_facts(self) -> None:
        rows = self._selected(self.facts)
        if not rows:
            QMessageBox.information(self, "방부", "지울 사실을 골라 주세요.")
            return
        keys = [self.facts.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]
        if QMessageBox.question(self, "방부", "이 사실을 잊을까요?\n" + "\n".join(f"- {k}" for k in keys)) \
                != QMessageBox.StandardButton.Yes:
            return
        self._try(lambda: [self.editor.delete_fact(k) for k in keys])

    # ── 일 ────────────────────────────────────────────────
    def _add_episode(self) -> None:
        dlg = EpisodeDialog(self)
        while dlg.exec():
            if self._try(lambda: self.editor.add_episode(dlg.text.toPlainText(), dlg.importance.value())):
                return

    def _edit_episode(self) -> None:
        rows = self._selected(self.episodes)
        if len(rows) != 1:
            QMessageBox.information(self, "방부", "고칠 일을 하나 골라 주세요.")
            return
        ep_id = self.episodes.item(rows[0], 0).data(Qt.ItemDataRole.UserRole)
        dlg = EpisodeDialog(self, self.episodes.item(rows[0], 2).text(),
                            int(self.episodes.item(rows[0], 1).data(Qt.ItemDataRole.UserRole)), editing=True)
        while dlg.exec():
            if self._try(lambda: self.editor.update_episode(ep_id, dlg.text.toPlainText(), dlg.importance.value())):
                return

    def _delete_episodes(self) -> None:
        rows = self._selected(self.episodes)
        if not rows:
            QMessageBox.information(self, "방부", "지울 일을 골라 주세요.")
            return
        items = [(self.episodes.item(r, 0).data(Qt.ItemDataRole.UserRole), self.episodes.item(r, 2).text()) for r in rows]
        preview = "\n".join(f"- {t[:60]}" for _, t in items[:10]) + (f"\n… 외 {len(items) - 10}개" if len(items) > 10 else "")
        if QMessageBox.question(self, "방부", f"이 일 {len(items)}개를 잊을까요?\n{preview}") != QMessageBox.StandardButton.Yes:
            return
        self._try(lambda: [self.editor.delete_episode(i) for i, _ in items])

    # ── 한꺼번에 ──────────────────────────────────────────
    def _forget_talk(self) -> None:
        self.editor.forget_conversation()
        QMessageBox.information(self, "방부", "지금 대화 흐름을 비웠어요. 다음 말부터 새로 시작해요.")

    def _clear_all(self) -> None:
        nf, ne = self.editor.counts()
        if not nf and not ne:
            QMessageBox.information(self, "방부", "지울 기억이 없어요.")
            return
        if QMessageBox.warning(self, "방부", f"사실 {nf}개와 일 {ne}개를 모두 잊을까요?\n되돌릴 수 없어요.",
                               QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                               QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._try(self.editor.clear_all)
