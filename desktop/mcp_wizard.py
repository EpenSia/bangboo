"""쉬운 MCP 연결 창: 명령·인자 대신 '폴더'나 '토큰'처럼 사람이 아는 것만 묻는다.

준비물(npx·Docker·실행 파일)이 없으면 무엇을 깔아야 하는지, 설치 명령 복사, 안내 페이지 열기,
실행 파일 직접 고르기를 같은 창에서 할 수 있게 한다. 권한은 언제나 '쓸 때마다 허락받기'로 시작.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QVBoxLayout, QWidget,
)

from desktop import theme
from desktop.ui_logic import qt_escape as esc
from logic_core.mcp import McpServerConfig, SecretStore
from logic_core.mcp_presets import Preset, Runner, available_runner, build_config, missing_inputs, picked_runner

# 실제 동작과 맞춤: 서버가 '읽기만 함'이라고 밝힌 도구는 알리고 바로 실행(auto_readonly 기본값), 나머지는 허락
CONNECT_NOTE = ("방부가 읽기만 하는 도구는 알리고 바로 쓰고, 무언가를 바꾸는 도구는 쓸 때마다 허락을 받아요. "
                "나중에 설정 'MCP' 탭에서 고치거나 지울 수 있어요.")


class ConnectWizard(QDialog):
    def __init__(self, parent: QWidget | None, preset: Preset, secrets: SecretStore, taken: set[str],
                 which: Callable[[str], str | None] = shutil.which):
        super().__init__(parent)
        self.preset = preset
        self.secrets = secrets
        self.taken = taken
        self.which = which
        self.picked: Runner | None = None
        self.runner: Runner | None = None
        self.result_cfg: McpServerConfig | None = None
        self.setWindowTitle(f"방부 · {preset.title} 연결하기")
        self.setMinimumWidth(560)
        quiet = theme.current().quiet

        head = QLabel(f"<b style='font-size:15pt'>{esc(preset.title)} 연결하기</b><br>"
                      f"{esc(preset.summary)}<br>"
                      f"<span style='color:{quiet}'>연결하면 이렇게 부탁할 수 있어요: "
                      + " · ".join(f"“{esc(e)}”" for e in preset.examples) + "</span>")
        head.setWordWrap(True)

        # ① 준비물
        self.prereq = QLabel()
        self.prereq.setWordWrap(True)
        prereq_buttons = QHBoxLayout()
        if preset.install_command:
            b = QPushButton("설치 명령 복사")
            b.setToolTip(preset.install_command)
            b.clicked.connect(self._copy_install)
            prereq_buttons.addWidget(b)
        guide = QPushButton("설치 안내 열기")
        guide.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(preset.install_url)))
        prereq_buttons.addWidget(guide)
        if preset.pick_program:
            pick = QPushButton("실행 파일 고르기")
            pick.clicked.connect(self._pick_program)
            prereq_buttons.addWidget(pick)
        recheck = QPushButton("다시 확인")
        recheck.clicked.connect(self._update)
        prereq_buttons.addWidget(recheck)
        prereq_buttons.addStretch()
        self.prereq_box = QWidget()
        box = QVBoxLayout(self.prereq_box)
        box.setContentsMargins(0, 0, 0, 0)
        box.addWidget(self.prereq)
        box.addLayout(prereq_buttons)

        form = QFormLayout()
        # ② 폴더
        self.folder = QLineEdit()
        if preset.needs_folder:
            self.folder.setReadOnly(True)
            self.folder.setPlaceholderText("방부가 들여다볼 폴더")
            choose = QPushButton("폴더 고르기")
            choose.clicked.connect(self._choose_folder)
            row = QHBoxLayout()
            row.addWidget(self.folder, 1)
            row.addWidget(choose)
            form.addRow("폴더", row)
        # ③ 토큰
        self.secret = QLineEdit()
        if preset.secret:
            self.secret.setEchoMode(QLineEdit.EchoMode.Password)
            self.secret.setPlaceholderText("붙여 넣기 (Windows 자격 증명 관리자에만 저장해요)")
            self.secret.textChanged.connect(self._update)
            make = QPushButton("토큰 만드는 곳 열기")
            make.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(preset.secret.help_url)))
            row = QHBoxLayout()
            row.addWidget(self.secret, 1)
            row.addWidget(make)
            form.addRow(preset.secret.label, row)
            hint = QLabel(preset.secret.hint)
            hint.setTextFormat(Qt.TextFormat.PlainText)
            hint.setWordWrap(True)
            hint.setStyleSheet(f"color:{quiet}")
            form.addRow("", hint)
        # ④ 읽기만
        self.readonly = QCheckBox("읽기만 하기 (추천) — 바꾸는 도구는 빼고 연결해요")
        self.readonly.setChecked(True)
        self.readonly.setVisible(preset.readonly_option)

        note = QLabel(CONNECT_NOTE)
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{quiet}")
        self.missing = QLabel()
        self.missing.setStyleSheet(f"color:{quiet}")

        self.ok = QPushButton("연결하기")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._accept)
        cancel = QPushButton("취소")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.missing, 1)
        bottom.addWidget(self.ok)
        bottom.addWidget(cancel)

        layout = QVBoxLayout(self)
        layout.addWidget(head)
        layout.addSpacing(6)
        layout.addWidget(self.prereq_box)
        layout.addLayout(form)
        layout.addWidget(self.readonly)
        layout.addWidget(note)
        layout.addLayout(bottom)
        self._update()

    # ── 상태 ───────────────────────────────────────────────
    def _update(self, *_args) -> None:
        self.runner = self.picked or available_runner(self.preset, self.which)
        if self.runner:
            where = self.runner.program if self.picked else (self.which(self.runner.program) or self.runner.program)
            self.prereq.setText(f"✔ 준비됨: {esc(self.runner.label)} <span style='color:{theme.current().quiet}'>"
                                f"({esc(str(where))})</span>")
        else:
            self.prereq.setText(f"⚠ {esc(self.preset.install_help)}")
        has_saved = False   # 새 연결이라 저장된 토큰은 없음
        missing = missing_inputs(self.preset, self.runner, self.folder.text(), self.secret.text(), has_saved)
        self.ok.setEnabled(not missing)
        self.missing.setText(("아직 필요: " + ", ".join(missing)) if missing else "")

    def _copy_install(self) -> None:
        QGuiApplication.clipboard().setText(self.preset.install_command)
        QMessageBox.information(self, "방부", f"복사했어요. PowerShell에 붙여 넣어 실행한 뒤, 방부를 다시 켜고 '다시 확인'을 눌러 주세요.\n\n"
                                              f"{self.preset.install_command}")

    def _pick_program(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"{self.preset.pick_program} 고르기", str(Path.home()),
                                              f"실행 파일 ({self.preset.pick_program} *.exe)")
        if path:
            self.picked = picked_runner(self.preset, str(Path(path)))
            self._update()

    def _choose_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "방부가 들여다볼 폴더 고르기", str(Path.home()))
        if folder:
            self.folder.setText(str(Path(folder)))
            self._update()

    def _accept(self) -> None:
        self._update()
        if not self.ok.isEnabled() or self.runner is None:
            return
        cfg = build_config(self.preset, self.runner, folder=self.folder.text(),
                           readonly=self.readonly.isChecked(), taken=self.taken)
        if self.preset.secret:
            try:
                self.secrets.set(cfg.name, self.preset.secret.key, self.secret.text().strip())
            except Exception as e:   # keyring 백엔드 문제 등
                QMessageBox.warning(self, "방부", f"토큰을 안전하게 저장하지 못했어요: {e}")
                return
        self.result_cfg = cfg
        self.accept()


class TokenDialog(QDialog):
    """토큰이 만료됐거나 틀렸을 때 새 토큰만 받는 작은 창. 값은 token 속성으로 (저장은 부르는 쪽에서)."""

    def __init__(self, parent: QWidget | None, title: str, label: str, hint: str = "", help_url: str = "",
                 resume: bool = False):
        super().__init__(parent)
        self.token = ""
        self.setWindowTitle(f"방부 · {title} 토큰 바꾸기")
        self.setMinimumWidth(560)
        quiet = theme.current().quiet

        head = QLabel(f"<b style='font-size:15pt'>{esc(title)} 토큰 바꾸기</b><br>"
                      f"{esc(title)}이(가) 토큰이 만료됐거나 올바르지 않다고 해요. 새 토큰을 넣으면 다시 연결할게요."
                      + ("<br>연결되면 아까 부탁하신 것을 이어서 할게요." if resume else ""))
        head.setWordWrap(True)

        self.edit = QLineEdit()
        self.edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.edit.setPlaceholderText("새 토큰 붙여 넣기 (Windows 자격 증명 관리자에만 저장해요)")
        self.edit.textChanged.connect(self._update)
        row = QHBoxLayout()
        row.addWidget(self.edit, 1)
        if help_url:
            make = QPushButton("토큰 만드는 곳 열기")
            make.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(help_url)))
            row.addWidget(make)
        form = QFormLayout()
        form.addRow(label, row)
        if hint:
            tip = QLabel(hint)
            tip.setTextFormat(Qt.TextFormat.PlainText)
            tip.setWordWrap(True)
            tip.setStyleSheet(f"color:{quiet}")
            form.addRow("", tip)

        self.ok = QPushButton("바꾸고 다시 연결")
        self.ok.setDefault(True)
        self.ok.clicked.connect(self._accept)
        cancel = QPushButton("나중에")
        cancel.clicked.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(self.ok)
        bottom.addWidget(cancel)

        layout = QVBoxLayout(self)
        layout.addWidget(head)
        layout.addSpacing(6)
        layout.addLayout(form)
        layout.addLayout(bottom)
        self._update()

    def _update(self, *_args) -> None:
        self.ok.setEnabled(bool(self.edit.text().strip()))

    def _accept(self) -> None:
        self.token = self.edit.text().strip()
        if self.token:
            self.accept()
