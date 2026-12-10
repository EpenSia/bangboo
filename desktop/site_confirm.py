"""'이 사이트들을 기준으로 검색할까요?' 확인 창.

방부(Claude)가 고른 사이트 이름과 주소를 보여 주고, 맞으면 [이대로 검색],
틀리면 [수정]을 눌러 주소를 직접 고치거나 사이트를 더하고 뺄 수 있다.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

from desktop import theme
from logic_core.abilities.web import MAX_SCOPE_SITES, check_url
from logic_core.tools import ToolError


class SiteConfirmDialog(QDialog):
    def __init__(self, proposals: list[dict], parent=None):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.setWindowTitle("방부가 확인해요 — 검색할 사이트")
        self.setMinimumWidth(520)
        self.result_urls: list[str] | None = None
        self._editing = False

        intro = QLabel("이 사이트들을 기준으로 검색을 요청하신 게 맞나요?<br>"
                       f"<span style='color:{theme.current().quiet}'>맞으면 [이대로 검색], 주소가 틀리면 [수정]을 눌러 고쳐 주세요. "
                       "이번 대답에서만 이 사이트 안에서 찾아요.</span>")
        intro.setWordWrap(True)

        self.rows_box = QWidget()
        self.grid = QGridLayout(self.rows_box)
        self.grid.setContentsMargins(0, 4, 0, 4)
        self.rows: list[tuple[QLineEdit, QLineEdit]] = []
        for p in proposals[:MAX_SCOPE_SITES]:
            self._add_row(p.get("name", ""), p.get("url", ""))

        self.add_button = QPushButton("+ 사이트 추가")
        self.add_button.clicked.connect(lambda: self._add_row("", "https://"))
        self.add_button.hide()

        self.error = QLabel("")
        self.error.setStyleSheet(f"color:{theme.PINK if theme.current().id == 'retro' else '#C0392B'};")
        self.error.setWordWrap(True)

        self.ok_button = QPushButton("이대로 검색")
        self.ok_button.setDefault(True)
        self.ok_button.clicked.connect(self._accept)
        self.edit_button = QPushButton("수정")
        self.edit_button.clicked.connect(self._toggle_edit)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        buttons = QHBoxLayout()
        buttons.addWidget(self.add_button)
        buttons.addStretch(1)
        buttons.addWidget(self.edit_button)
        buttons.addWidget(cancel)
        buttons.addWidget(self.ok_button)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.rows_box)
        layout.addWidget(self.error)
        layout.addLayout(buttons)

    def _add_row(self, name: str, url: str) -> None:
        if len(self.rows) >= MAX_SCOPE_SITES:
            self.error.setText(f"사이트는 {MAX_SCOPE_SITES}개까지 정할 수 있어요.")
            return
        r = len(self.rows)
        name_edit, url_edit = QLineEdit(name), QLineEdit(url)
        name_edit.setPlaceholderText("이름")
        url_edit.setPlaceholderText("https://...")
        name_edit.setMaximumWidth(140)
        for e in (name_edit, url_edit):
            e.setReadOnly(not self._editing)
        self.grid.addWidget(name_edit, r, 0)
        self.grid.addWidget(url_edit, r, 1)
        self.rows.append((name_edit, url_edit))
        if self._editing:
            url_edit.setFocus()
            url_edit.selectAll()

    def _toggle_edit(self) -> None:
        self._editing = True
        for name_edit, url_edit in self.rows:
            name_edit.setReadOnly(False)
            url_edit.setReadOnly(False)
        self.add_button.show()
        self.edit_button.setEnabled(False)
        self.ok_button.setText("고친 대로 검색")
        if self.rows:
            self.rows[0][1].setFocus()
            self.rows[0][1].selectAll()

    def _accept(self) -> None:
        urls, bad = [], []
        for name_edit, url_edit in self.rows:
            url = url_edit.text().strip()
            if not url or url == "https://":
                continue          # 비우면 그 사이트는 뺌
            try:
                urls.append(check_url(url))
            except ToolError as e:
                bad.append(f"{name_edit.text() or url}: {e}")
        if bad:
            self.error.setText("주소를 확인해 주세요.\n" + "\n".join(bad))
            return
        if not urls:
            self.error.setText("사이트를 하나 이상 남겨 주세요. 범위 없이 찾으려면 [취소] 후 다시 물어봐 주세요.")
            return
        self.result_urls = urls
        self.accept()

    def urls(self) -> list[str] | None:
        """창을 띄우고 기다린다. 확인하면 주소 목록, 취소하면 None."""
        return self.result_urls if self.exec() == QDialog.DialogCode.Accepted else None
