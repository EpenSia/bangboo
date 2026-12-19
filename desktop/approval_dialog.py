"""한 번에 여러 개 허락받기: 방부가 하려는 일을 목록으로 보여 주고, 뺄 것만 체크를 풀게 한다.

모두 체크된 채로 열려서 전부 괜찮으면 버튼 하나로 끝난다. 창을 닫거나 '모두 거절'이면 아무것도 하지 않는다.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout, QWidget,
)

from desktop import theme
from desktop.ui_logic import approval_rows
from logic_core.core import BatchAnswer


class BatchApprovalDialog(QDialog):
    def __init__(self, parent: QWidget | None, texts: list[str]):
        super().__init__(parent)
        self.texts = texts
        self.answer: BatchAnswer | None = None
        self.setWindowTitle(f"방부가 허락을 구해요 — {len(texts)}개")
        self.setMinimumSize(680, 460)
        quiet = theme.current().quiet

        root, rows = approval_rows(texts)
        head = QLabel(f"방부가 아래 {len(texts)}개를 하려고 해요. 빼고 싶은 것만 체크를 풀어 주세요.")
        head.setWordWrap(True)
        where = QLabel(f"기준 폴더: {root}")
        where.setTextFormat(Qt.TextFormat.PlainText)
        where.setStyleSheet(f"color:{quiet}")
        where.setVisible(bool(root))

        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setAlternatingRowColors(True)
        for (label, detail), full in zip(rows, texts):
            item = QListWidgetItem(f"[{label}]  {detail}" if label else detail)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setToolTip(full)                      # 줄인 경로 대신 전체 문장
            self.list.addItem(item)
        self.list.itemChanged.connect(self._update)
        self.list.itemDoubleClicked.connect(self._toggle)

        all_on = QPushButton("모두 선택")
        all_on.clicked.connect(lambda: self._set_all(True))
        all_off = QPushButton("모두 해제")
        all_off.clicked.connect(lambda: self._set_all(False))
        self.count = QLabel()
        self.count.setStyleSheet(f"color:{quiet}")
        tools = QHBoxLayout()
        tools.addWidget(all_on)
        tools.addWidget(all_off)
        tools.addStretch()
        tools.addWidget(self.count)

        self.rest = QCheckBox("이번 부탁에서 이어지는 작업은 더 묻지 않고 하기 (대화 기록에는 남아요)")

        self.ok = QPushButton()
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._accept)
        deny = QPushButton("모두 거절")
        deny.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(self.ok)
        bottom.addWidget(deny)

        layout = QVBoxLayout(self)
        layout.addWidget(head)
        layout.addWidget(where)
        layout.addWidget(self.list, 1)
        layout.addLayout(tools)
        layout.addWidget(self.rest)
        layout.addLayout(bottom)
        self._update()

    def checked(self) -> list[bool]:
        return [self.list.item(i).checkState() == Qt.CheckState.Checked for i in range(self.list.count())]

    def _set_all(self, on: bool) -> None:
        state = Qt.CheckState.Checked if on else Qt.CheckState.Unchecked
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(state)
        self._update()

    def _toggle(self, item: QListWidgetItem) -> None:
        on = item.checkState() == Qt.CheckState.Checked
        item.setCheckState(Qt.CheckState.Unchecked if on else Qt.CheckState.Checked)

    def _update(self, *_args) -> None:
        n, total = sum(self.checked()), self.list.count()
        self.count.setText(f"{total}개 중 {n}개 선택")
        self.ok.setText("모두 허락" if n == total else f"선택한 {n}개만 허락")
        self.ok.setEnabled(n > 0)

    def _accept(self) -> None:
        self.answer = BatchAnswer(self.checked(), allow_rest=self.rest.isChecked())
        self.accept()
