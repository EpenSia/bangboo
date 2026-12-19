"""설정 창의 '캐릭터'(이름·성격·말소리), '외형'(감정별 그림), '앱'(실행할 앱), '웹·문서'(즐겨찾기·브라우저·문서 폴더), '보안'(감시·발견·격리), '청소'(임시 파일·메모리), '문서 검색'(RAG 폴더), '일반'(자동 실행·모델·예산·알림 규칙) 탭."""

from __future__ import annotations

import html
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable

from PySide6.QtCore import Qt, QTime, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QImageReader, QMovie
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QSpinBox, QTimeEdit, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from desktop import autostart, theme
from desktop.appearance import EMOTION_LABELS, EMOTIONS, AppearanceError, AppearanceStore, check_image_file
from desktop.character import load_movie, load_pixmap
from desktop.theme import THEME_NAMES, accent as theme_accent, box_qss
from desktop.ui_logic import IMAGE_EXTS, find_character_image
from logic_core.abilities.apps import (
    MAX_APP_NAME_LEN, default_launcher, list_start_menu_apps, parse_aliases, validate_app_entry,
)
from logic_core.abilities.cleanup import CleanupReport, analyze, clean, read_memory_status, temp_roots
from logic_core.abilities.documents import default_opener
from logic_core.abilities.web import (
    MAX_SITE_NAME_LEN, browser_path_for, check_url, make_opener, validate_bookmark,
)
from logic_core.security.assistant import run_defender_scan
from logic_core.security.defender import DefenderStatusCache
from logic_core.security.scanner import Finding, SecurityScanner
from logic_core.rag.index import DocumentIndex
from logic_core.persona import MAX_DESCRIPTION_LEN, MAX_NAME_LEN, PRESETS, CharacterProfile
from logic_core.settings import Settings
from logic_core.speech import MAX_SYLLABLE_LEN, VOICE_PACKS, custom_voice, make_speech
from logic_core.tools import ToolError
from logic_core.listen import MODELS, clean_wake_words, wake_word_problem
from logic_core.mcp import (
    PERMISSIONS, McpManager, McpServerConfig, SecretStore, claude_desktop_config_path, clean_server_name,
    import_claude_desktop, split_command,
)
from logic_core.mcp_presets import catalog_cards
from logic_core.rag.semantic import MODELS as SEMANTIC_MODELS, SemanticIndex
from logic_core.screen import PERMISSIONS as SCREEN_PERMISSIONS
from logic_core.webpage import PERMISSIONS as WEB_PERMISSIONS
from logic_core.tts import DEFAULT_EDGE_VOICE, EDGE_VOICES, ENGINES, LENGTHS
from logic_core.usage import DEFAULT_MODEL, MODEL_CHOICES, UsageTracker
from logic_core.version import __version__

PREVIEW_LINES = [("안녕하세요!", "happy"), ("오늘 일정이 세 개 남았어요!", "excited"),
                 ("오래 기다렸어요...", "sad"), ("방금 뭐라고 했어요?", "confused")]


# ── 캐릭터 탭 ─────────────────────────────────────────────
class CharacterTab(QWidget):
    profile_changed = Signal(object)   # CharacterProfile

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings

        self.preset = QComboBox()
        self.preset.addItem("프리셋 불러오기…")
        self.preset.addItems(list(PRESETS))
        self.preset.activated.connect(self._load_preset)

        self.name = QLineEdit()
        self.name.setMaxLength(MAX_NAME_LEN)
        self.description = QPlainTextEdit()
        self.description.setFixedHeight(90)
        self.description.setPlaceholderText("어떤 성격인지, 어떻게 말하는지 적어 주세요.")

        self.voice = QComboBox()
        for pack in VOICE_PACKS.values():
            self.voice.addItem(pack.label, pack.id)
        self.voice.addItem("직접 만들기", "custom")
        self.voice.currentIndexChanged.connect(self._update_custom_visibility)

        # 직접 만들기: 시작 + 늘임×N + 끝  (예: 삐 + 요 → 삐요, 삐요요)
        self.custom_start, self.custom_stretch, self.custom_end = (QLineEdit() for _ in range(3))
        custom_row = QHBoxLayout()
        for label, edit, hint in (("시작", self.custom_start, "삐"), ("늘임", self.custom_stretch, "요"),
                                  ("끝", self.custom_end, "")):
            edit.setMaxLength(MAX_SYLLABLE_LEN)
            edit.setPlaceholderText(hint)
            edit.setFixedWidth(60)
            edit.textChanged.connect(self._update_preview)
            custom_row.addWidget(QLabel(label))
            custom_row.addWidget(edit)
        custom_row.addStretch()
        self.custom_box = QWidget()
        self.custom_box.setLayout(custom_row)

        self.preview = QLabel()
        self.preview.setTextFormat(Qt.TextFormat.RichText)
        self.preview.setStyleSheet(box_qss())
        self.voice.currentIndexChanged.connect(self._update_preview)

        save = QPushButton("저장")
        save.clicked.connect(self._save)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(save)

        form = QFormLayout()
        form.addRow("프리셋", self.preset)
        form.addRow("이름", self.name)
        form.addRow("성격", self.description)
        form.addRow("말소리", self.voice)
        form.addRow("", self.custom_box)
        form.addRow("미리보기", self.preview)

        note = QLabel("말소리는 '웅나나!(안녕하세요!)'처럼 말풍선에 붙는 소리예요. "
                      "'사람처럼 말하기'를 고르면 소리 없이 뜻만 보여요.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{theme.current().quiet}")

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(note)
        layout.addStretch()
        layout.addLayout(buttons)

        self._fill(settings.character)

    def _fill(self, profile: CharacterProfile) -> None:
        self.name.setText(profile.name)
        self.description.setPlainText(profile.description)
        index = self.voice.findData(profile.voice)
        self.voice.setCurrentIndex(index if index >= 0 else 0)
        self.custom_start.setText(profile.custom.get("start", ""))
        self.custom_stretch.setText(profile.custom.get("stretch", ""))
        self.custom_end.setText(profile.custom.get("end", ""))
        self._update_custom_visibility()
        self._update_preview()

    def _load_preset(self, index: int) -> None:
        if index <= 0:
            return
        self._fill(PRESETS[self.preset.itemText(index)])
        self.preset.setCurrentIndex(0)   # 다시 고를 수 있게

    def _form_profile(self) -> CharacterProfile:
        return CharacterProfile(
            name=self.name.text().strip(),
            description=self.description.toPlainText().strip(),
            voice=self.voice.currentData(),
            custom={"start": self.custom_start.text(), "stretch": self.custom_stretch.text(),
                    "end": self.custom_end.text()},
        )

    def _update_custom_visibility(self) -> None:
        self.custom_box.setVisible(self.voice.currentData() == "custom")

    def _update_preview(self) -> None:
        try:
            if self.voice.currentData() == "custom":
                pack = custom_voice(self.custom_start.text(), self.custom_stretch.text(), self.custom_end.text())
            else:
                pack = VOICE_PACKS[self.voice.currentData()]
        except ValueError as e:
            self.preview.setText(f"<span style='color:#C0392B'>{html.escape(str(e))}</span>")
            return
        lines = []
        for text, emotion in PREVIEW_LINES:
            speech = make_speech(text, emotion, pack)
            if speech:
                if theme.current().id == "retro":
                    lines.append(f"<b style='color:{theme.LIME}'>▶ {html.escape(speech)}</b> ({text})")
                else:
                    lines.append(f"<b>{html.escape(speech)}</b> ({text})")
            else:
                lines.append(text)
        self.preview.setText("<br>".join(lines))

    def _save(self) -> None:
        profile = self._form_profile()
        if len(profile.description) > MAX_DESCRIPTION_LEN:
            QMessageBox.warning(self, "방부", f"성격 설명은 {MAX_DESCRIPTION_LEN}글자까지 넣을 수 있어요.")
            return
        try:
            profile.validate()
        except ValueError as e:
            QMessageBox.warning(self, "방부", str(e))
            return
        previous = self.settings.character
        self.settings.character = profile
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            self.settings.character = previous
            QMessageBox.warning(self, "방부", str(e))
            return
        self.profile_changed.emit(profile)
        QMessageBox.information(self, "방부", "캐릭터 설정을 저장했어요. 다음 대화부터 바로 적용돼요.")


# ── 외형 탭 ───────────────────────────────────────────────
def qt_can_open(path: Path) -> bool:
    """복사하기 전에 Qt가 실제로 읽을 수 있는 그림인지 확인 (확장자만 바꾼 가짜 파일 거르기)."""
    if path.suffix.lower() == ".svg":
        return QSvgRenderer(str(path)).isValid()
    return QImageReader(str(path)).canRead()


def _downloads_dir() -> Path:
    """기본 저장 위치: 다운로드 폴더 (없으면 홈)."""
    d = Path.home() / "Downloads"
    return d if d.is_dir() else Path.home()


class EmotionSlot(QFrame):
    """감정 하나의 그림 칸: 미리보기 + 드래그 앤 드롭 + 파일 찾기 + 기본값."""

    changed = Signal()
    PREVIEW = 84

    def __init__(self, emotion: str, store: AppearanceStore):
        super().__init__()
        self.emotion = emotion
        self.store = store
        self._movie: QMovie | None = None
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self._apply_idle_border()

        self.image = QLabel()
        self.image.setFixedSize(self.PREVIEW, self.PREVIEW)
        self.image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.title = QLabel(
            f"<b>{EMOTION_LABELS[emotion]}</b> <span style='color:{theme.current().quiet}'>{emotion}</span>"
        )
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.source = QLabel()
        self.source.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.source.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        browse = QPushButton("파일 찾기")
        browse.clicked.connect(self._browse)
        self.reset_button = QPushButton("기본값")
        self.reset_button.clicked.connect(self._reset)
        buttons = QHBoxLayout()
        buttons.addWidget(browse)
        buttons.addWidget(self.reset_button)
        self.save_button = QPushButton("⬇ 내려받기")
        self.save_button.setToolTip("지금 적용된 이 표정 그림을 파일로 저장해요")
        self.save_button.clicked.connect(self._save)

        layout = QVBoxLayout(self)
        layout.addWidget(self.image, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.title)
        layout.addWidget(self.source)
        layout.addLayout(buttons)
        layout.addWidget(self.save_button)
        self.refresh()

    def _apply_idle_border(self) -> None:
        if theme.current().id == "retro":
            self.setStyleSheet(
                f"EmotionSlot {{ border:2px dashed {theme.CYAN}; border-radius:10px; background:#101014; }}"
            )
        else:
            self.setStyleSheet("EmotionSlot { border:2px dashed #9BB8B3; border-radius:10px; }")

    def refresh(self) -> None:
        self._apply_idle_border()
        if self._movie is not None:
            self._movie.stop()
            self.image.clear()
            self._movie.deleteLater()
            self._movie = None
        custom = self.store.custom_image(self.emotion)
        path = find_character_image(self.emotion)
        if path is None:
            self.image.setText("(없음)")
        elif path.suffix.lower() == ".gif":
            self._movie = load_movie(path, self.PREVIEW)
            self.image.setMovie(self._movie)
            self._movie.start()
        else:
            self.image.setPixmap(load_pixmap(path, self.PREVIEW))
        if custom:
            self.source.setText(f"내 그림 ({custom.suffix[1:]})")
        elif path and path.parent == self.store.folder:
            self.source.setText("내 '보통' 그림 사용 중")
        else:
            self.source.setText("기본 그림")
        self.reset_button.setEnabled(custom is not None)
        self.save_button.setEnabled(path is not None)

    def _apply(self, file_path: str) -> None:
        try:
            path = check_image_file(file_path)
            if not qt_can_open(path):
                raise AppearanceError("그림 파일을 열 수 없어요. 파일이 손상됐거나 형식이 맞지 않아요.")
            self.store.set_image(self.emotion, path)
        except (AppearanceError, OSError) as e:
            QMessageBox.warning(self, "방부", str(e))
            return
        self.changed.emit()

    def _browse(self) -> None:
        patterns = " ".join(f"*{ext}" for ext in IMAGE_EXTS)
        file_path, _ = QFileDialog.getOpenFileName(self, f"'{EMOTION_LABELS[self.emotion]}' 그림 고르기", "",
                                                   f"그림 ({patterns})")
        if file_path:
            self._apply(file_path)

    def _reset(self) -> None:
        self.store.reset(self.emotion)
        self.changed.emit()

    def _save(self) -> None:
        source = self.store.applied_image(self.emotion)
        if source is None:
            return
        ext = source.suffix.lower()
        default = str(_downloads_dir() / f"bangboo_{self.emotion}{ext}")
        file_path, _ = QFileDialog.getSaveFileName(self, f"'{EMOTION_LABELS[self.emotion]}' 그림 내려받기", default,
                                                   f"그림 (*{ext})")
        if not file_path:
            return
        try:
            saved = self.store.export_image(self.emotion, file_path)
        except (AppearanceError, OSError) as e:
            QMessageBox.warning(self, "방부", f"저장하지 못했어요: {e}")
            return
        QMessageBox.information(self, "방부", f"저장했어요!\n{saved}")

    # 드래그 앤 드롭
    @staticmethod
    def _dropped_file(event) -> str | None:
        urls = event.mimeData().urls() if event.mimeData().hasUrls() else []
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = urls[0].toLocalFile()
        return path if Path(path).suffix.lower() in IMAGE_EXTS else None

    def dragEnterEvent(self, event) -> None:
        if self._dropped_file(event):
            if theme.current().id == "retro":
                self.setStyleSheet(
                    f"EmotionSlot {{ border:2px solid {theme.LIME}; border-radius:10px; background:#202026; }}"
                )
            else:
                self.setStyleSheet("EmotionSlot { border:2px solid #2F5E5A; border-radius:10px; background:#EAF7F3; }")
            event.acceptProposedAction()

    def dragLeaveEvent(self, event) -> None:
        self._apply_idle_border()

    def dropEvent(self, event) -> None:
        self.dragLeaveEvent(event)
        file_path = self._dropped_file(event)
        if file_path:
            event.acceptProposedAction()
            self._apply(file_path)


class AppearanceTab(QWidget):
    appearance_changed = Signal()

    def __init__(self, store: AppearanceStore):
        super().__init__()
        self.store = store

        intro = QLabel(
            "감정마다 그림을 끌어다 놓거나 '파일 찾기'로 고르세요. GIF 애니메이션도 돼요.<br>"
            "<b>'보통' 그림만 바꿔도</b> 나머지 표정에 그 그림을 써요. "
            "고른 그림은 복사해 두기 때문에 원본을 옮겨도 괜찮아요."
        )
        intro.setWordWrap(True)

        grid = QGridLayout()
        self.slots: list[EmotionSlot] = []
        for i, emotion in enumerate(EMOTIONS):
            slot = EmotionSlot(emotion, store)
            slot.changed.connect(self._on_changed)
            self.slots.append(slot)
            grid.addWidget(slot, i // 4, i % 4)

        reset_all = QPushButton("모두 기본 그림으로")
        reset_all.clicked.connect(self._reset_all)
        export_all = QPushButton("⬇ 전체 내려받기 (zip)")
        export_all.setToolTip("지금 적용된 7가지 표정 그림을 zip 하나로 저장해요. 압축을 풀어 다시 끌어다 놓으면 복원돼요.")
        export_all.clicked.connect(self._export_all)
        buttons = QHBoxLayout()
        buttons.addWidget(export_all)
        buttons.addStretch()
        buttons.addWidget(reset_all)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addLayout(grid)
        layout.addStretch()
        layout.addLayout(buttons)

    def _on_changed(self) -> None:
        for slot in self.slots:   # '보통'을 바꾸면 다른 칸 미리보기도 바뀌므로 전부 새로 그림
            slot.refresh()
        self.appearance_changed.emit()

    def _export_all(self) -> None:
        default = str(_downloads_dir() / "bangboo_appearance.zip")
        file_path, _ = QFileDialog.getSaveFileName(self, "외형 전체 내려받기", default, "zip 파일 (*.zip)")
        if not file_path:
            return
        try:
            names = self.store.export_all(file_path)
        except (AppearanceError, OSError) as e:
            QMessageBox.warning(self, "방부", f"저장하지 못했어요: {e}")
            return
        saved = Path(file_path)
        if saved.suffix.lower() != ".zip":
            saved = saved.with_suffix(".zip")
        QMessageBox.information(self, "방부", f"{len(names)}개 그림을 저장했어요!\n{saved}")

    def _reset_all(self) -> None:
        answer = QMessageBox.question(self, "방부", "모든 표정을 기본 그림으로 되돌릴까요?")
        if answer == QMessageBox.StandardButton.Yes:
            self.store.reset_all()
            self._on_changed()


# ── 앱 탭 ─────────────────────────────────────────────────
class StartMenuPicker(QDialog):
    """시작 메뉴 앱 목록에서 하나 고르기 (Store 앱도 경로를 몰라도 등록 가능)."""

    def __init__(self, apps: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setWindowTitle("시작 메뉴에서 앱 고르기")
        self.setMinimumSize(380, 460)
        self.apps = apps
        self.chosen: tuple[str, str] | None = None

        self.search = QLineEdit()
        self.search.setPlaceholderText("검색 (예: Claude)")
        self.search.textChanged.connect(self._filter)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        layout.addWidget(buttons)
        self._filter("")

    def _filter(self, text: str) -> None:
        self.list.clear()
        key = text.strip().lower()
        for name, path in self.apps:
            if key in name.lower():
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, (name, path))
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def accept(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        self.chosen = item.data(Qt.ItemDataRole.UserRole)
        super().accept()


class AppsTab(QWidget):
    apps_changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.editing: str | None = None   # 수정 중인 앱의 원래 이름 (새로 만들기면 None)

        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["이름", "별칭", "경로"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_select)

        self.name = QLineEdit()
        self.name.setMaxLength(MAX_APP_NAME_LEN)
        self.aliases = QLineEdit()
        self.aliases.setPlaceholderText("쉼표로 구분 (예: 젠레스 존 제로, ZZZ)")
        self.path = QLineEdit()
        self.path.setPlaceholderText("실행 파일(.exe), 바로가기(.lnk) 또는 시작 메뉴에서 고르기")
        browse = QPushButton("파일 찾기")
        browse.clicked.connect(self._browse)
        start_menu = QPushButton("시작 메뉴에서 찾기")
        start_menu.clicked.connect(self._pick_from_start_menu)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path)
        path_row.addWidget(browse)
        path_row.addWidget(start_menu)

        form = QFormLayout()
        form.addRow("이름", self.name)
        form.addRow("별칭", self.aliases)
        form.addRow("경로", path_row)

        new = QPushButton("새로 만들기")
        new.clicked.connect(self._clear_form)
        self.delete_button = QPushButton("삭제")
        self.delete_button.clicked.connect(self._delete)
        test = QPushButton("실행해 보기")
        test.clicked.connect(self._test_launch)
        save = QPushButton("저장")
        save.clicked.connect(self._save)
        buttons = QHBoxLayout()
        buttons.addWidget(new)
        buttons.addWidget(self.delete_button)
        buttons.addStretch()
        buttons.addWidget(test)
        buttons.addWidget(save)

        note = QLabel("방부는 여기 등록된 앱만 실행해요. 이름이나 별칭으로 \"ZZZ 켜줘\"처럼 부르면 돼요.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{theme.current().quiet}")

        layout = QVBoxLayout(self)
        layout.addWidget(note)
        layout.addWidget(self.table)
        layout.addLayout(form)
        layout.addLayout(buttons)

        self._reload_table()
        self._clear_form()

    # 목록
    def _reload_table(self, select: str | None = None) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for row, (name, info) in enumerate(self.settings.apps.items()):
            self.table.insertRow(row)
            for col, text in enumerate([name, ", ".join(info.get("aliases", [])), info.get("path", "")]):
                self.table.setItem(row, col, QTableWidgetItem(text))
            if name == select:
                self.table.selectRow(row)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)

    def _on_select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        name = self.table.item(rows[0].row(), 0).text()
        info = self.settings.apps.get(name, {})
        self.editing = name
        self.name.setText(name)
        self.aliases.setText(", ".join(info.get("aliases", [])))
        self.path.setText(info.get("path", ""))
        self.delete_button.setEnabled(True)

    def _clear_form(self) -> None:
        self.editing = None
        self.table.clearSelection()
        for edit in (self.name, self.aliases, self.path):
            edit.clear()
        self.delete_button.setEnabled(False)
        self.name.setFocus()

    # 경로 고르기
    def _browse(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "실행할 앱 고르기", "", "실행 파일 (*.exe *.lnk *.url)")
        if file_path:
            self.path.setText(str(Path(file_path)))   # Windows 경로 모양(\)으로
            if not self.name.text().strip():
                self.name.setText(Path(file_path).stem[:MAX_APP_NAME_LEN])

    def _pick_from_start_menu(self) -> None:
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            apps = list_start_menu_apps()
        except Exception as e:
            apps, error = [], str(e)
        else:
            error = ""
        finally:
            QGuiApplication.restoreOverrideCursor()
        if not apps:
            QMessageBox.warning(self, "방부", error or "시작 메뉴 앱 목록을 찾지 못했어요.")
            return
        picker = StartMenuPicker(apps, self)
        if picker.exec() and picker.chosen:
            name, path = picker.chosen
            self.path.setText(path)
            if not self.name.text().strip():
                self.name.setText(name[:MAX_APP_NAME_LEN])

    # 저장 / 삭제 / 실행해 보기
    def _save(self) -> None:
        name, path = self.name.text().strip(), self.path.text().strip()
        aliases = parse_aliases(self.aliases.text())
        problem = validate_app_entry(name, path, aliases, self.settings.apps, editing=self.editing)
        if problem:
            QMessageBox.warning(self, "방부", problem)
            return

        previous = dict(self.settings.apps)
        # 이름을 바꾼 경우 예전 항목을 지우되, 목록 순서는 유지
        new_apps = {}
        for old_name, info in self.settings.apps.items():
            if old_name == self.editing:
                new_apps[name] = {"path": path, "aliases": aliases}
            else:
                new_apps[old_name] = info
        if self.editing is None:
            new_apps[name] = {"path": path, "aliases": aliases}
        self.settings.apps = new_apps
        if not self._persist(previous):
            return
        self.editing = name
        self._reload_table(select=name)
        QMessageBox.information(self, "방부", f"'{name}'을(를) 저장했어요. 이제 \"{name} 켜줘\"라고 하면 실행할게요.")

    def _delete(self) -> None:
        if self.editing is None:
            return
        answer = QMessageBox.question(self, "방부", f"'{self.editing}'을(를) 목록에서 지울까요?")
        if answer != QMessageBox.StandardButton.Yes:
            return
        previous = dict(self.settings.apps)
        self.settings.apps = {k: v for k, v in self.settings.apps.items() if k != self.editing}
        if self._persist(previous):
            self._reload_table()
            self._clear_form()

    def _persist(self, previous: dict) -> bool:
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            self.settings.apps = previous   # 저장에 실패하면 화면과 파일이 어긋나지 않게 되돌림
            QMessageBox.warning(self, "방부", str(e))
            return False
        self.apps_changed.emit()
        return True

    def _test_launch(self) -> None:
        path = self.path.text().strip()
        problem = validate_app_entry(self.name.text().strip() or "시험", path, [], {}, None)
        if problem:
            QMessageBox.warning(self, "방부", problem)
            return
        try:
            default_launcher(path)
        except OSError as e:
            QMessageBox.warning(self, "방부", f"실행하지 못했어요: {e}")


# ── 웹·문서 탭 ────────────────────────────────────────────
class WebTab(QWidget):
    web_changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings
        self.editing: str | None = None

        # 브라우저
        self.browser = QComboBox()
        self.browser.activated.connect(self._save_browser)
        browser_note = QLabel("앱 탭에 등록한 브라우저(.exe) 중에서 고를 수 있어요.")
        browser_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        # 즐겨찾기
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["이름", "별칭", "주소"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.itemSelectionChanged.connect(self._on_select)
        self.table.setMinimumHeight(150)

        self.name = QLineEdit()
        self.name.setMaxLength(MAX_SITE_NAME_LEN)
        self.aliases = QLineEdit()
        self.aliases.setPlaceholderText("쉼표로 구분 (예: 카카오 지도)")
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://map.kakao.com")

        new = QPushButton("새로 만들기")
        new.clicked.connect(self._clear_form)
        self.delete_button = QPushButton("삭제")
        self.delete_button.clicked.connect(self._delete)
        test = QPushButton("열어 보기")
        test.clicked.connect(self._test_open)
        save = QPushButton("저장")
        save.clicked.connect(self._save_bookmark)
        buttons = QHBoxLayout()
        buttons.addWidget(new)
        buttons.addWidget(self.delete_button)
        buttons.addStretch()
        buttons.addWidget(test)
        buttons.addWidget(save)

        # 문서 폴더
        self.docs = QLineEdit()
        self.docs.setReadOnly(True)
        change_docs = QPushButton("변경")
        change_docs.clicked.connect(self._change_docs)
        open_docs = QPushButton("폴더 열기")
        open_docs.clicked.connect(self._open_docs)
        reset_docs = QPushButton("기본값")
        reset_docs.clicked.connect(self._reset_docs)
        docs_row = QHBoxLayout()
        docs_row.addWidget(self.docs)
        docs_row.addWidget(change_docs)
        docs_row.addWidget(open_docs)
        docs_row.addWidget(reset_docs)

        form = QFormLayout()
        form.addRow("이름", self.name)
        form.addRow("별칭", self.aliases)
        form.addRow("주소", self.url)

        top = QFormLayout()
        top.addRow("브라우저", self.browser)
        top.addRow("", browser_note)

        site_note = QLabel("\"카카오맵 열어줘\"처럼 말하면 여기 등록된 사이트를 열어요. "
                           "목록에 없는 주소는 열기 전에 꼭 허락을 받아요.")
        site_note.setWordWrap(True)
        site_note.setStyleSheet(f"color:{theme.current().quiet}")
        docs_note = QLabel("\"여행 계획 짜서 메모장에 써줘\"라고 하면 이 폴더에 .txt로 저장하고 열어요. "
                           "기존 파일은 덮어쓰지 않아요.")
        docs_note.setWordWrap(True)
        docs_note.setStyleSheet(f"color:{theme.current().quiet}")

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addSpacing(6)
        layout.addWidget(QLabel("<b>즐겨찾기 사이트</b>"))
        layout.addWidget(site_note)
        layout.addWidget(self.table)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addSpacing(6)
        layout.addWidget(QLabel("<b>문서 폴더</b>"))
        layout.addWidget(docs_note)
        layout.addLayout(docs_row)

        self._reload()
        self._clear_form()

    def showEvent(self, event) -> None:
        self._reload_browsers()   # 앱 탭에서 브라우저를 새로 등록했을 수 있음
        super().showEvent(event)

    def _reload(self, select: str | None = None) -> None:
        self._reload_browsers()
        self.docs.setText(str(self.settings.documents_folder()))
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        for row, (name, info) in enumerate(self.settings.bookmarks.items()):
            self.table.insertRow(row)
            for col, text in enumerate([name, ", ".join(info.get("aliases", [])), info.get("url", "")]):
                self.table.setItem(row, col, QTableWidgetItem(text))
            if name == select:
                self.table.selectRow(row)
        self.table.resizeColumnsToContents()
        self.table.blockSignals(False)

    def _reload_browsers(self) -> None:
        self.browser.blockSignals(True)
        self.browser.clear()
        self.browser.addItem("기본 브라우저", "")
        for name, info in self.settings.apps.items():
            if browser_path_for(name, self.settings.apps):
                self.browser.addItem(name, name)
        index = self.browser.findData(self.settings.browser)
        self.browser.setCurrentIndex(index if index >= 0 else 0)
        self.browser.blockSignals(False)

    def _persist(self, rollback) -> bool:
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            rollback()
            QMessageBox.warning(self, "방부", str(e))
            return False
        self.web_changed.emit()
        return True

    # 브라우저
    def _save_browser(self) -> None:
        previous = self.settings.browser
        self.settings.browser = self.browser.currentData() or ""

        def rollback():
            self.settings.browser = previous
        self._persist(rollback)

    # 즐겨찾기
    def _on_select(self) -> None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return
        name = self.table.item(rows[0].row(), 0).text()
        info = self.settings.bookmarks.get(name, {})
        self.editing = name
        self.name.setText(name)
        self.aliases.setText(", ".join(info.get("aliases", [])))
        self.url.setText(info.get("url", ""))
        self.delete_button.setEnabled(True)

    def _clear_form(self) -> None:
        self.editing = None
        self.table.clearSelection()
        for edit in (self.name, self.aliases, self.url):
            edit.clear()
        self.delete_button.setEnabled(False)

    def _save_bookmark(self) -> None:
        name, url = self.name.text().strip(), self.url.text().strip()
        aliases = parse_aliases(self.aliases.text())
        problem = validate_bookmark(name, url, aliases, self.settings.bookmarks, editing=self.editing)
        if problem:
            QMessageBox.warning(self, "방부", problem)
            return
        entry = {"url": check_url(url), "aliases": aliases}
        previous = dict(self.settings.bookmarks)
        updated = {}
        for old, info in self.settings.bookmarks.items():
            updated[name if old == self.editing else old] = entry if old == self.editing else info
        if self.editing is None:
            updated[name] = entry
        self.settings.bookmarks = updated

        def rollback():
            self.settings.bookmarks = previous
        if self._persist(rollback):
            self.editing = name
            self._reload(select=name)
            QMessageBox.information(self, "방부", f"'{name}'을(를) 저장했어요. 이제 \"{name} 열어줘\"라고 하면 열게요.")

    def _delete(self) -> None:
        if self.editing is None:
            return
        if QMessageBox.question(self, "방부", f"'{self.editing}'을(를) 즐겨찾기에서 지울까요?") != QMessageBox.StandardButton.Yes:
            return
        previous = dict(self.settings.bookmarks)
        self.settings.bookmarks = {k: v for k, v in self.settings.bookmarks.items() if k != self.editing}

        def rollback():
            self.settings.bookmarks = previous
        if self._persist(rollback):
            self._reload()
            self._clear_form()

    def _test_open(self) -> None:
        try:
            url = check_url(self.url.text())
            make_opener(browser_path_for(self.settings.browser, self.settings.apps))(url)
        except (ToolError, OSError) as e:
            QMessageBox.warning(self, "방부", str(e))

    # 문서 폴더
    def _change_docs(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "문서를 저장할 폴더 고르기", str(self.settings.documents_folder()))
        if folder:
            self._set_docs(str(Path(folder)))

    def _reset_docs(self) -> None:
        self._set_docs("")

    def _set_docs(self, value: str) -> None:
        previous = self.settings.documents_dir
        self.settings.documents_dir = value

        def rollback():
            self.settings.documents_dir = previous
        if self._persist(rollback):
            self.docs.setText(str(self.settings.documents_folder()))

    def _open_docs(self) -> None:
        folder = self.settings.documents_folder()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            default_opener(folder)
        except OSError as e:
            QMessageBox.warning(self, "방부", f"폴더를 열지 못했어요: {e}")


# ── 보안 탭 ───────────────────────────────────────────────
LEVEL_LABELS = {"high": "높음", "medium": "보통"}
STATUS_LABELS = {"new": "확인 필요", "stopped": "꺼 둠", "quarantined": "격리됨", "trusted": "신뢰함", "gone": "사라짐"}


class SecurityTab(QWidget):
    security_changed = Signal(bool)   # 켜짐/꺼짐
    scan_requested = Signal()

    def __init__(self, scanner: SecurityScanner, defender: DefenderStatusCache | None = None):
        super().__init__()
        self.scanner = scanner
        self.defender = defender
        self.defender_label = QLabel()

        self.enabled = QCheckBox("보안 감시 켜기")
        self.enabled.toggled.connect(self._toggle)
        consent = QLabel(
            "켜면 아래 폴더에 <b>새로 생긴 실행 파일</b>, <b>자동 실행 등록</b>, <b>새로 실행된 프로그램</b>을 1분마다 확인해요. "
            "파일 이름·위치·서명 같은 정보만 보고, 파일 내용은 읽거나 보내지 않아요. "
            "켤 때 이미 있던 파일은 알리지 않아요.<br>"
            "<span style='color:#C0392B'>방부의 감시는 백신을 대신하지 않는 보조 기능이에요.</span>"
        )
        consent.setWordWrap(True)

        self.folders = QListWidget()
        self.folders.setMaximumHeight(80)
        add = QPushButton("폴더 추가")
        add.clicked.connect(self._add_folder)
        remove = QPushButton("선택 폴더 빼기")
        remove.clicked.connect(self._remove_folder)
        folder_buttons = QHBoxLayout()
        folder_buttons.addWidget(add)
        folder_buttons.addWidget(remove)
        folder_buttons.addStretch()

        self.autoruns = QCheckBox("자동 실행 항목도 감시 (시작프로그램 폴더, 레지스트리 Run)")
        self.autoruns.toggled.connect(self._toggle_autoruns)
        self.system = QCheckBox("시스템도 감시 (예약 작업·서비스, 새로 실행된 프로그램과 무엇이 실행했는지, "
                                  "쉬는 동안 CPU·그래픽카드를 많이 쓰는 프로그램, 서명 없는 프로그램의 인터넷 연결)")
        self.system.toggled.connect(self._toggle_system)

        self.findings = QTableWidget(0, 4)
        self.findings.setHorizontalHeaderLabels(["발견 시각", "파일", "위험도", "상태"])
        self.findings.horizontalHeader().setStretchLastSection(True)
        self.findings.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.findings.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.findings.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.findings.itemSelectionChanged.connect(self._show_detail)
        self.detail = QLabel("발견 항목을 고르면 이유가 여기에 나와요.")
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet(box_qss())

        actions = QHBoxLayout()
        self.action_buttons = []
        for label, handler in (("끄기", self._terminate), ("격리", self._quarantine), ("신뢰", self._trust),
                               ("Defender 검사", self._defender), ("위치 열기", self._open_location)):
            b = QPushButton(label)
            b.clicked.connect(handler)
            actions.addWidget(b)
            self.action_buttons.append(b)
        actions.addStretch()
        scan = QPushButton("지금 검사")
        scan.clicked.connect(self._scan_now)
        refresh = QPushButton("새로고침")
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        actions.addWidget(scan)

        self.quarantine = QListWidget()
        self.quarantine.setMaximumHeight(70)
        restore = QPushButton("선택 파일 복원")
        restore.clicked.connect(self._restore)

        layout = QVBoxLayout(self)
        layout.addWidget(self.enabled)
        layout.addWidget(consent)
        layout.addWidget(self.defender_label)
        layout.addWidget(QLabel("<b>감시 폴더</b>"))
        layout.addWidget(self.folders)
        layout.addLayout(folder_buttons)
        layout.addWidget(self.autoruns)
        layout.addWidget(self.system)
        ioc_row = QHBoxLayout()
        self.ioc_label = QLabel()
        self.ioc_label.setWordWrap(True)
        self.ioc_label.setToolTip("보안 업체·기관이 공개한 악성 파일 해시(SHA-256), 악성 서버 IP·도메인 목록을 "
                                  ".txt로 넣으면 새 파일·실행 중인 프로그램·인터넷 연결과 대조해요. 한 줄에 하나, # 뒤는 설명.")
        open_ioc = QPushButton("IoC 폴더 열기")
        open_ioc.clicked.connect(self._open_ioc_folder)
        ioc_row.addWidget(self.ioc_label, 1)
        ioc_row.addWidget(open_ioc)
        layout.addLayout(ioc_row)
        layout.addWidget(QLabel("<b>발견한 것</b>"))
        layout.addWidget(self.findings)
        layout.addWidget(self.detail)
        layout.addLayout(actions)
        layout.addWidget(QLabel("<b>격리된 파일</b>"))
        layout.addWidget(self.quarantine)
        layout.addWidget(restore, alignment=Qt.AlignmentFlag.AlignRight)
        self.refresh()

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)

    def _open_ioc_folder(self) -> None:
        folder = self.scanner.ioc.folder
        folder.mkdir(parents=True, exist_ok=True)
        readme = folder / "읽어보세요.txt"
        if not readme.exists():
            readme.write_text(
                "# 이 폴더에 .txt(또는 .csv) 파일로 악성 정보를 넣으면 방부가 대조해요.\n"
                "# 한 줄에 하나: SHA-256 해시, IP, 도메인. '#' 뒤는 설명. hxxp, [.] 같은 무력화 표기도 읽어요.\n"
                "# 예)\n"
                "# 275a021bbfb6489e54d471899f7db9d1663fc695ec2fe2a2c4538aabf651fd0f  # EICAR 테스트 파일 (해롭지 않은 시험용)\n"
                "# 203.0.113.50\n"
                "# evil-example[.]com\n"
                "# 공개 목록 예: abuse.ch (MalwareBazaar·ThreatFox·URLhaus), KISA 보호나라 공지\n",
                encoding="utf-8")
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder.resolve())))

    def refresh(self) -> None:
        self.detail.setStyleSheet(box_qss())
        status = self.defender.get() if self.defender else None
        text = status.summary() if status else "확인하지 못함 (잠시 뒤 새로고침하거나, 다른 백신을 쓰는 중일 수 있어요)"
        color = "#C0392B" if status and status.realtime is False and not status.other_antivirus else theme_accent()
        self.defender_label.setText(f"Windows Defender: <span style='color:{color}'><b>{html.escape(text)}</b></span>")
        state = self.scanner.state
        for widget, value in ((self.enabled, state.enabled), (self.autoruns, state.watch_autoruns),
                              (self.system, state.watch_system)):
            widget.blockSignals(True)
            widget.setChecked(value)
            widget.blockSignals(False)
        self.folders.clear()
        self.folders.addItems(state.folders)
        self.scanner.ioc.refresh()
        n = self.scanner.ioc.count
        self.ioc_label.setText(f"알려진 악성 목록(IoC): <b>{n}개</b> 항목과 대조 중" if n else
                               "알려진 악성 목록(IoC): 없음 — 악성 해시·IP·도메인 목록을 넣으면 대조해요")

        self._items = list(reversed(self.scanner.findings()))   # 최근 것부터
        self.findings.setRowCount(0)
        for row, f in enumerate(self._items):
            self.findings.insertRow(row)
            for col, text in enumerate([f.found_at.replace("T", " "), f.name,
                                        LEVEL_LABELS.get(f.level, f.level), STATUS_LABELS.get(f.status, f.status)]):
                self.findings.setItem(row, col, QTableWidgetItem(text))
        self.findings.resizeColumnsToContents()
        self._show_detail()

        self.quarantine.clear()
        for meta in self.scanner.quarantined():
            item = QListWidgetItem(f"{Path(meta['original']).name}  ←  {meta['original']}  ({meta['quarantined_at']})")
            item.setData(Qt.ItemDataRole.UserRole, meta["id"])
            self.quarantine.addItem(item)

    def _selected(self) -> Finding | None:
        rows = self.findings.selectionModel().selectedRows()
        return self._items[rows[0].row()] if rows else None

    def _show_detail(self) -> None:
        f = self._selected()
        for b in self.action_buttons:
            b.setEnabled(f is not None and f.status in ("new", "stopped"))
        if f is not None and f.pid is None:
            self.action_buttons[0].setEnabled(False)   # '끄기'는 실행 중으로 발견된 것만
        if f is None:
            self.detail.setText("발견 항목을 고르면 이유가 여기에 나와요.")
            return
        reasons = "".join(f"<br>· {html.escape(r)}" for r in f.reasons)
        self.detail.setText(f"<b>{html.escape(f.name)}</b> ({html.escape(f.kind)}, 위험도 "
                            f"{LEVEL_LABELS.get(f.level, f.level)})<br>{html.escape(f.path)}{reasons}")

    # 켜기/끄기, 폴더
    def _toggle(self, on: bool) -> None:
        if on:
            self.scanner.enable(self.scanner.state.folders or None, self.autoruns.isChecked())
        else:
            self.scanner.disable()
        self.refresh()
        self.security_changed.emit(on)

    def _toggle_autoruns(self, on: bool) -> None:
        with self.scanner.lock:
            self.scanner.state.watch_autoruns = on
            self.scanner.state.initialized = False if on else self.scanner.state.initialized   # 새 기준선
            self.scanner._save()

    def _toggle_system(self, on: bool) -> None:
        with self.scanner.lock:
            self.scanner.state.watch_system = on
            if on:   # 다시 켜면 그 사이 생긴 것은 기준선으로 (한꺼번에 알리지 않게)
                self.scanner.state.tasks = self.scanner.state.services = self.scanner.state.seen_processes = None
            self.scanner._save()

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "감시할 폴더 고르기")
        if folder and str(Path(folder)) not in self.scanner.state.folders:
            self.scanner.set_folders(self.scanner.state.folders + [str(Path(folder))])
            self.refresh()

    def _remove_folder(self) -> None:
        item = self.folders.currentItem()
        if item:
            self.scanner.set_folders([f for f in self.scanner.state.folders if f != item.text()])
            self.refresh()

    # 조치
    def _run_action(self, action, confirm: str | None = None) -> None:
        f = self._selected()
        if f is None:
            return
        if confirm and QMessageBox.question(self, "방부", confirm.format(name=f.name)) != QMessageBox.StandardButton.Yes:
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            message = action(f)
        except (ValueError, OSError, ToolError) as e:
            message = str(e)
        finally:
            QGuiApplication.restoreOverrideCursor()
        QMessageBox.information(self, "방부", message)
        self.refresh()

    def _terminate(self) -> None:
        self._run_action(lambda f: self.scanner.terminate(f.id),
                         "실행 중인 '{name}'을(를) 끌까요?\n저장하지 않은 작업이 있다면 사라질 수 있어요.")

    def _quarantine(self) -> None:
        self._run_action(lambda f: self.scanner.quarantine(f.id),
                         "'{name}'을(를) 격리할까요?\n지우지 않고 실행 못 하게 옮겨 두며, 나중에 복원할 수 있어요.")

    def _trust(self) -> None:
        self._run_action(lambda f: self.scanner.trust(f.id),
                         "'{name}'을(를) 믿을 수 있는 파일로 기록할까요?\n직접 받은 파일이 맞을 때만 신뢰해 주세요.")

    def _defender(self) -> None:
        self._run_action(lambda f: run_defender_scan(Path(f.path)))

    def _open_location(self) -> None:
        f = self._selected()
        if f is None:
            return
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", f.path])   # 탐색기에서 파일을 선택한 채로 열기
            else:
                default_opener(Path(f.path).parent)
        except OSError as e:
            QMessageBox.warning(self, "방부", f"위치를 열지 못했어요: {e}")

    def _restore(self) -> None:
        item = self.quarantine.currentItem()
        if item is None:
            return
        if QMessageBox.question(self, "방부", "이 파일을 원래 위치로 복원할까요?\n복원한 파일은 신뢰 목록에 들어가요.") \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            message = self.scanner.restore(item.data(Qt.ItemDataRole.UserRole))
        except (ValueError, OSError) as e:
            message = str(e)
        QMessageBox.information(self, "방부", message)
        self.refresh()

    def _scan_now(self) -> None:
        if not self.scanner.state.enabled:
            QMessageBox.information(self, "방부", "먼저 '보안 감시 켜기'를 체크해 주세요.")
            return
        self.scan_requested.emit()
        QMessageBox.information(self, "방부", "검사를 시작했어요. 잠시 뒤 '새로고침'을 눌러 결과를 확인해 주세요.")


# ── 청소 탭 ───────────────────────────────────────────────
EVERY_CHOICES = [("매일", 1), ("3일마다", 3), ("매주", 7)]
AGE_CHOICES = [("1일 지난 파일", 1), ("3일 지난 파일", 3), ("7일 지난 파일", 7)]


class CleanupTab(QWidget):
    cleanup_changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.settings = settings

        # 메모리
        self.memory = QLabel("‘새로고침’을 누르면 메모리 사용 현황을 보여 줘요.")
        self.memory.setWordWrap(True)
        memory_refresh = QPushButton("메모리 현황 새로고침")
        memory_refresh.clicked.connect(self._refresh_memory)
        memory_note = QLabel("RAM은 Windows가 자동으로 관리해요. 억지로 비우면 효과가 잠깐이고 오히려 느려질 수 있어서, "
                             "방부는 많이 쓰는 프로그램을 알려 드리는 것까지만 해요.")
        memory_note.setWordWrap(True)
        memory_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        # 임시 파일
        self.plan = QLabel()
        self.plan.setWordWrap(True)
        analyze_button = QPushButton("분석")
        analyze_button.clicked.connect(self._analyze)
        clean_button = QPushButton("지금 정리")
        clean_button.clicked.connect(self._clean_now)
        temp_buttons = QHBoxLayout()
        temp_buttons.addWidget(analyze_button)
        temp_buttons.addWidget(clean_button)
        temp_buttons.addStretch()

        # 자동 정리
        self.auto = QCheckBox("임시 파일 자동 정리 켜기")
        self.every = QComboBox()
        for label, days in EVERY_CHOICES:
            self.every.addItem(label, days)
        self.age = QComboBox()
        for label, days in AGE_CHOICES:
            self.age.addItem(label, days)
        self.last = QLabel()
        self.last.setStyleSheet(f"color:{theme.current().quiet}")
        for widget in (self.every, self.age):
            widget.activated.connect(self._save_options)
        self.auto.toggled.connect(self._save_options)

        auto_form = QFormLayout()
        auto_form.addRow("", self.auto)
        auto_form.addRow("주기", self.every)
        auto_form.addRow("정리 대상", self.age)
        auto_form.addRow("마지막 자동 정리", self.last)

        roots = ", ".join(str(r) for r in temp_roots())
        temp_note = QLabel(f"정리 위치: {html.escape(roots)}<br>최근 파일과 지금 쓰고 있는 파일은 건드리지 않아요. "
                           "지운 파일은 되돌릴 수 없어요.")
        temp_note.setWordWrap(True)
        temp_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<b>메모리 (RAM)</b>"))
        layout.addWidget(self.memory)
        layout.addWidget(memory_refresh, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(memory_note)
        layout.addSpacing(8)
        layout.addWidget(QLabel("<b>임시 파일</b>"))
        layout.addWidget(temp_note)
        layout.addWidget(self.plan)
        layout.addLayout(temp_buttons)
        layout.addSpacing(8)
        layout.addWidget(QLabel("<b>자동 정리</b>"))
        layout.addLayout(auto_form)
        layout.addStretch()
        self._fill()

    def _fill(self) -> None:
        c = self.settings.cleanup
        self.auto.blockSignals(True)
        self.auto.setChecked(c.auto)
        self.auto.blockSignals(False)
        for combo, value in ((self.every, c.every_days), (self.age, c.min_age_days)):
            index = combo.findData(value)
            combo.setCurrentIndex(index if index >= 0 else 0)
        if c.last_run:
            report = CleanupReport(**{k: v for k, v in c.last_report.items() if k in CleanupReport.__dataclass_fields__})
            self.last.setText(f"{c.last_run.replace('T', ' ')} — {report.summary(done=True)}")
        else:
            self.last.setText("아직 없어요")

    def _save_options(self, *_args) -> None:
        c = self.settings.cleanup
        previous = (c.auto, c.every_days, c.min_age_days)
        c.auto, c.every_days, c.min_age_days = self.auto.isChecked(), self.every.currentData(), self.age.currentData()
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            c.auto, c.every_days, c.min_age_days = previous
            QMessageBox.warning(self, "방부", str(e))
            self._fill()
            return
        self.cleanup_changed.emit()

    def _busy(self, work):
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            return work()
        finally:
            QGuiApplication.restoreOverrideCursor()

    def _refresh_memory(self) -> None:
        status = self._busy(read_memory_status)
        self.memory.setText(html.escape(status.summary()) if status else "메모리 정보를 읽지 못했어요.")

    def _analyze(self) -> None:
        plan = self._busy(lambda: analyze(None, self.settings.cleanup.min_age_days))
        self.plan.setText(f"{html.escape(plan.summary(done=False))} (최근 파일 {plan.skipped_recent:,}개는 남겨 둬요)")

    def _clean_now(self) -> None:
        days = self.settings.cleanup.min_age_days
        plan = self._busy(lambda: analyze(None, days))
        if plan.files == 0:
            QMessageBox.information(self, "방부", "지금은 정리할 임시 파일이 없어요.")
            return
        if QMessageBox.question(self, "방부", f"{plan.summary(done=False)}\n{days}일 넘은 파일만 지우고, "
                                "지운 파일은 되돌릴 수 없어요. 정리할까요?") != QMessageBox.StandardButton.Yes:
            return
        report = self._busy(lambda: clean(None, days))
        QMessageBox.information(self, "방부", report.summary(done=True))
        self.plan.setText(html.escape(report.summary(done=True)))


# ── 문서 검색 탭 ──────────────────────────────────────────
class DocumentsTab(QWidget):
    rag_changed = Signal(bool)     # 켜짐/꺼짐 또는 폴더 변경
    reindex_requested = Signal()

    def __init__(self, settings: Settings, index: DocumentIndex, is_running: Callable[[], bool] = lambda: False,
                 semantic: SemanticIndex | None = None):
        super().__init__()
        self.settings = settings
        self.index = index
        self.is_running = is_running
        self.semantic = semantic

        self.enabled = QCheckBox("문서 검색 켜기")
        self.enabled.toggled.connect(self._toggle)
        consent = QLabel(
            "등록한 폴더의 문서를 이 PC 안에서 색인해 두고, 방부에게 질문하면 <b>관련된 부분만</b> Claude API로 보내 답해요. "
            "색인과 검색은 PC 안에서만 해서 비용이 들지 않아요.<br>"
            "<b>.env, 키·인증서 파일, 이름에 secret·password·credential이 들어간 파일</b>과 .git·.venv·node_modules는 읽지 않아요."
        )
        consent.setWordWrap(True)

        self.folders = QListWidget()
        self.folders.setMaximumHeight(90)
        add = QPushButton("폴더 추가")
        add.clicked.connect(self._add_folder)
        remove = QPushButton("선택 폴더 빼기")
        remove.clicked.connect(self._remove_folder)
        reindex = QPushButton("지금 다시 읽기")
        reindex.clicked.connect(self._reindex)
        refresh = QPushButton("새로고침")
        refresh.clicked.connect(self.refresh)
        buttons = QHBoxLayout()
        for b in (add, remove):
            buttons.addWidget(b)
        buttons.addStretch()
        buttons.addWidget(refresh)
        buttons.addWidget(reindex)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setStyleSheet(f"color:{theme.current().quiet}")

        # 의미 검색 (임베딩)
        self.meaning = QCheckBox("뜻으로도 찾기 (의미 검색) — 낱말이 달라도 뜻이 가까운 부분을 찾아요")
        self.meaning.setToolTip("예: '휴가 신청 방법'으로 '연차 사용 절차' 문서를 찾음.\n"
                                "PC 안에서 도는 다국어 모델을 써서 문서는 밖으로 나가지 않아요 (처음 한 번 모델 내려받기).")
        self.meaning.toggled.connect(self._toggle_meaning)
        self.meaning_model = QComboBox()
        for key, label in SEMANTIC_MODELS.items():
            self.meaning_model.addItem(f"{label} — {key.split('/')[-1]}", key)
        self.meaning_model.activated.connect(self._change_meaning_model)
        self.meaning_status = QLabel()
        self.meaning_status.setWordWrap(True)
        self.meaning_status.setStyleSheet(f"color:{theme.current().quiet}")
        self.meaning.setEnabled(semantic is not None)
        self.meaning_model.setEnabled(semantic is not None)

        # 비용 없이 검색만 미리 해 보기
        self.query = QLineEdit()
        self.query.setPlaceholderText("검색 시험 (예: 상태 엔진 규칙) — Enter")
        self.query.returnPressed.connect(self._try_search)
        self.results = QLabel()
        self.results.setWordWrap(True)
        self.results.setTextFormat(Qt.TextFormat.RichText)
        self.results.setStyleSheet(box_qss())

        layout = QVBoxLayout(self)
        layout.addWidget(self.enabled)
        layout.addWidget(consent)
        layout.addWidget(QLabel("<b>문서 폴더</b>"))
        layout.addWidget(self.folders)
        layout.addLayout(buttons)
        layout.addWidget(self.status)
        layout.addWidget(self.meaning)
        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("모델"))
        model_row.addWidget(self.meaning_model, 1)
        layout.addLayout(model_row)
        layout.addWidget(self.meaning_status)
        layout.addWidget(QLabel("<b>검색 시험</b> (API를 쓰지 않아요)"))
        layout.addWidget(self.query)
        layout.addWidget(self.results)
        layout.addStretch()
        self.refresh()

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)

    def refresh(self) -> None:
        self.results.setStyleSheet(box_qss())
        rag = self.settings.rag
        self.enabled.blockSignals(True)
        self.enabled.setChecked(rag.enabled)
        self.enabled.blockSignals(False)
        self.folders.clear()
        self.folders.addItems(rag.folders)
        st = self.index.status
        text = f"색인된 파일 {st.files:,}개, 조각 {st.chunks:,}개"
        if st.updated_at:
            text += f" · 마지막으로 읽은 시각 {st.updated_at.replace('T', ' ')}"
        if st.skipped:
            text += f" · 읽지 못한 파일 {st.skipped:,}개"
        if self.is_running():
            text += " · <b>지금 읽는 중…</b>"
        if st.errors:
            text += "<br>" + "<br>".join(html.escape(e) for e in st.errors[:3])
        self.status.setText(text)
        for w, value in ((self.meaning, rag.semantic),):
            w.blockSignals(True)
            w.setChecked(value)
            w.blockSignals(False)
        self.meaning_model.setCurrentIndex(max(0, self.meaning_model.findData(rag.semantic_model)))
        if self.semantic is None:
            self.meaning_status.setText("")
        elif rag.semantic:
            self.meaning_status.setText("의미 검색: " + html.escape(self.semantic.status.summary()))
        else:
            self.meaning_status.setText("의미 검색: 꺼져 있어요 (낱말 검색만)")

    def _save(self, rollback) -> bool:
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            rollback()
            QMessageBox.warning(self, "방부", str(e))
            self.refresh()
            return False
        self.rag_changed.emit(self.settings.rag.enabled)
        return True

    def _toggle(self, on: bool) -> None:
        previous = self.settings.rag.enabled
        if on and not self.settings.rag.folders:
            QMessageBox.information(self, "방부", "먼저 '폴더 추가'로 읽을 폴더를 골라 주세요.")
            self.refresh()
            return
        self.settings.rag.enabled = on

        def rollback():
            self.settings.rag.enabled = previous
        self._save(rollback)
        self.refresh()

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "방부가 읽을 문서 폴더 고르기")
        if not folder:
            return
        folder = str(Path(folder))
        if folder in self.settings.rag.folders:
            return
        previous = list(self.settings.rag.folders)
        self.settings.rag.folders.append(folder)

        def rollback():
            self.settings.rag.folders = previous
        if self._save(rollback) and self.settings.rag.enabled:
            self.reindex_requested.emit()
        self.refresh()

    def _remove_folder(self) -> None:
        item = self.folders.currentItem()
        if item is None:
            return
        previous = list(self.settings.rag.folders)
        self.settings.rag.folders = [f for f in previous if f != item.text()]

        def rollback():
            self.settings.rag.folders = previous
        if self._save(rollback):
            self.reindex_requested.emit()   # 뺀 폴더의 문서를 색인에서 정리
        self.refresh()

    def _reindex(self) -> None:
        if not self.settings.rag.enabled:
            QMessageBox.information(self, "방부", "먼저 '문서 검색 켜기'를 체크해 주세요.")
            return
        self.reindex_requested.emit()
        QMessageBox.information(self, "방부", "다시 읽기 시작했어요. 잠시 뒤 '새로고침'을 눌러 확인해 주세요.")

    def _toggle_meaning(self, on: bool) -> None:
        previous = self.settings.rag.semantic
        self.settings.rag.semantic = on

        def rollback():
            self.settings.rag.semantic = previous
        if self._save(rollback) and on:
            self.reindex_requested.emit()          # 바로 벡터 만들기 시작
        self.refresh()

    def _change_meaning_model(self, *_args) -> None:
        previous = self.settings.rag.semantic_model
        model = self.meaning_model.currentData()
        if model == previous:
            return
        self.settings.rag.semantic_model = model

        def rollback():
            self.settings.rag.semantic_model = previous
        if self._save(rollback) and self.settings.rag.semantic:
            self.reindex_requested.emit()          # 모델이 바뀌면 벡터를 새로 만듦
        self.refresh()

    def _try_search(self) -> None:
        use = self.semantic if (self.settings.rag.semantic and self.semantic is not None and self.semantic.ready) else None
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            hits = self.index.search(self.query.text(), k=5, semantic=use)
        except Exception as e:   # 의미 검색 모델 문제
            hits = self.index.search(self.query.text(), k=5)
            use = None
            self.meaning_status.setText(f"⚠ 의미 검색 실패, 낱말 검색만 했어요: {html.escape(str(e))}")
        finally:
            QGuiApplication.restoreOverrideCursor()
        if not hits:
            self.results.setText("찾은 내용이 없어요.")
            return
        quiet = theme.current().quiet
        rows = []
        for h in hits:
            preview = html.escape(h.text[:160]).replace("\n", " ")
            rows.append(f"<b>{html.escape(Path(h.path).name)}</b> ({h.start_line}~{h.end_line}줄) "
                        f"<span style='color:{quiet}'>{preview}…</span>")
        how = "낱말 + 뜻" if use else "낱말"
        self.results.setText(f"<span style='color:{quiet}'>검색 방식: {how}</span><br>" + "<br>".join(rows))


# ── 일반 탭 ───────────────────────────────────────────────
class GeneralTab(QWidget):
    general_changed = Signal()

    def __init__(self, settings: Settings, usage: UsageTracker):
        super().__init__()
        self.settings = settings
        self.usage = usage

        # 자동 실행
        self.autostart = QCheckBox("Windows를 켤 때 방부도 같이 켜기")
        self.autostart.setEnabled(sys.platform == "win32")
        self.autostart.toggled.connect(self._toggle_autostart)

        # 모델
        self.model_chat = QComboBox()
        self.model_docs = QComboBox()
        self.model_docs.addItem("대화 모델과 같게", "")
        for model, label in MODEL_CHOICES:
            self.model_chat.addItem(label, model)
            self.model_docs.addItem(label, model)
        model_note = QLabel("일상 대화는 Haiku로도 충분해요. 비용이 Sonnet의 약 1/20이에요.")
        model_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        # 예산
        self.budget = QDoubleSpinBox()
        self.budget.setRange(0, 1000)
        self.budget.setDecimals(2)
        self.budget.setSingleStep(1)
        self.budget.setPrefix("$ ")
        self.budget.setSpecialValueText("끔")
        self.stop_over = QCheckBox("예산을 넘으면 대화 쉬기 (알림·감시·청소는 계속)")
        self.usage_label = QLabel()
        self.usage_label.setWordWrap(True)
        usage_refresh = QPushButton("새로고침")
        usage_refresh.clicked.connect(self._refresh_usage)
        usage_row = QHBoxLayout()
        usage_row.addWidget(self.usage_label, 1)
        usage_row.addWidget(usage_refresh)
        usage_note = QLabel("가격표로 계산한 예상치예요. 실제 청구액은 Claude Console에서 확인해 주세요.")
        usage_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        # 알림 규칙
        self.quiet_start = QTimeEdit()
        self.quiet_end = QTimeEdit()
        for t in (self.quiet_start, self.quiet_end):
            t.setDisplayFormat("HH:mm")
        quiet_row = QHBoxLayout()
        quiet_row.addWidget(self.quiet_start)
        quiet_row.addWidget(QLabel("부터"))
        quiet_row.addWidget(self.quiet_end)
        quiet_row.addWidget(QLabel("까지 (같게 하면 조용한 시간 없음)"))
        quiet_row.addStretch()
        self.daily_limit = QSpinBox()
        self.daily_limit.setRange(0, 30)
        self.daily_limit.setSuffix(" 번 (긴급 알림은 제외)")

        logs = QPushButton("로그 폴더 열기")
        logs.clicked.connect(self._open_logs)
        self.check_updates = QCheckBox("하루 한 번 새 버전 확인 (GitHub Releases, 보내는 정보 없음)")
        self.screen = QComboBox()
        for key, label in SCREEN_PERMISSIONS.items():
            self.screen.addItem(label, key)
        self.screen.setToolTip("'이 화면 뭐야?'처럼 물으면 보던 창을 찍어 Claude에게 보여 줘요. 파일로 저장하지 않아요.")
        self.theme = QComboBox()
        for key, label in THEME_NAMES.items():
            self.theme.addItem(label, key)
        self.theme.setToolTip("레트로: 어두운 브라운관 화면과 카세트테이프 라벨 느낌 / 클래식: 처음의 밝은 디자인\n"
                              "바로 바뀌어요. 이미 열려 있던 창 일부는 다시 열면 바뀌어요.")
        self.web = QComboBox()
        for key, label in WEB_PERMISSIONS.items():
            self.web.addItem(label, key)
        self.web.setToolTip("'이 링크 요약해줘'처럼 주소를 주면 그 페이지 글을 가져와요. 허락 창에 사이트와 주소가 보여요.\n"
                            "(지금 보는 페이지 읽기는 브라우저에서 온 주소라 알리고 바로 읽어요)")
        version = QLabel(f"방부 집사 v{__version__}")
        version.setStyleSheet(f"color:{theme.current().quiet}")

        form = QFormLayout()
        form.addRow("", self.autostart)
        form.addRow("대화 모델", self.model_chat)
        form.addRow("문서 작성 모델", self.model_docs)
        form.addRow("", model_note)
        form.addRow("월 예산", self.budget)
        form.addRow("", self.stop_over)
        form.addRow("이번 달 사용량", usage_row)
        form.addRow("", usage_note)
        form.addRow("조용한 시간", quiet_row)
        form.addRow("하루 알림 수", self.daily_limit)
        form.addRow("업데이트", self.check_updates)
        form.addRow("화면 테마", self.theme)
        form.addRow("화면 보여 주기", self.screen)
        form.addRow("웹 페이지 읽기", self.web)
        self.web_search = QCheckBox("회사·뉴스 같은 정보를 인터넷에서 찾아 답하기 (Claude 웹 검색)")
        self.web_search.setToolTip("검색 1번에 약 $0.01 (1,000번에 $10, 토큰 요금은 따로). 대답 한 번에 최대 3번까지 찾아요.\n"
                                   "검색어는 Anthropic을 통해 검색 서비스로 전달돼요. 끄면 검색 화면을 띄워 주기만 해요.")
        form.addRow("인터넷 검색", self.web_search)
        self.dev_mode = QCheckBox("시험용 명령 쓰기 (/notice, /energy, /debug, /state)")
        self.dev_mode.setToolTip("입력창에 '/'를 쳤을 때 시험용 명령도 목록에 보여 주고 실행해요.\n"
                                 "평소에는 꺼 두어도 쓰는 데 지장이 없어요.")
        form.addRow("개발자 모드", self.dev_mode)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addStretch()
        bottom = QHBoxLayout()
        bottom.addWidget(logs)
        bottom.addStretch()
        bottom.addWidget(version)
        layout.addLayout(bottom)

        self._fill()
        for combo in (self.model_chat, self.model_docs):
            combo.activated.connect(self._save)
        self.budget.editingFinished.connect(self._save)
        self.stop_over.toggled.connect(self._save)
        self.check_updates.toggled.connect(self._save)
        self.screen.activated.connect(self._save)
        self.web.activated.connect(self._save)
        self.web_search.toggled.connect(self._save)
        self.dev_mode.toggled.connect(self._save)
        self.theme.activated.connect(self._save)
        for t in (self.quiet_start, self.quiet_end):
            t.editingFinished.connect(self._save)
        self.daily_limit.editingFinished.connect(self._save)

    def showEvent(self, event) -> None:
        self._refresh_usage()
        super().showEvent(event)

    def _fill(self) -> None:
        g = self.settings.general
        self.autostart.blockSignals(True)
        self.autostart.setChecked(autostart.is_enabled())
        self.autostart.blockSignals(False)
        chat = g.model_chat or os.getenv("BANGBOO_MODEL") or DEFAULT_MODEL
        self.model_chat.setCurrentIndex(max(0, self.model_chat.findData(chat)))
        self.model_docs.setCurrentIndex(max(0, self.model_docs.findData(g.model_docs)))
        self.budget.setValue(g.budget_usd)
        self.stop_over.blockSignals(True)
        self.stop_over.setChecked(g.stop_over_budget)
        self.stop_over.blockSignals(False)
        self.quiet_start.setTime(QTime.fromString(g.quiet_start, "HH:mm"))
        self.quiet_end.setTime(QTime.fromString(g.quiet_end, "HH:mm"))
        self.daily_limit.setValue(g.daily_limit)
        self.check_updates.blockSignals(True)
        self.check_updates.setChecked(g.check_updates)
        self.check_updates.blockSignals(False)
        self.screen.setCurrentIndex(max(0, self.screen.findData(g.screen_permission)))
        self.web.setCurrentIndex(max(0, self.web.findData(g.web_permission)))
        self.web_search.setChecked(g.web_search)
        self.dev_mode.blockSignals(True)
        self.dev_mode.setChecked(g.dev_mode)
        self.dev_mode.blockSignals(False)
        self.theme.setCurrentIndex(max(0, self.theme.findData(g.theme)))
        self._refresh_usage()

    def _refresh_usage(self) -> None:
        text = self.usage.summary()
        budget = self.settings.general.budget_usd
        if budget > 0:
            cost = self.usage.month_cost()
            color = "#C0392B" if cost >= budget * 0.8 else theme_accent()
            text += f"<br><span style='color:{color}'>예산 ${budget:.2f} 중 {cost / budget * 100:.0f}% 사용</span>"
        self.usage_label.setText(text)

    def _save(self, *_args) -> None:
        g = self.settings.general
        previous = g.to_dict()
        g.model_chat = self.model_chat.currentData() or ""
        g.model_docs = self.model_docs.currentData() or ""
        g.budget_usd = round(self.budget.value(), 2)
        g.stop_over_budget = self.stop_over.isChecked()
        g.quiet_start = self.quiet_start.time().toString("HH:mm")
        g.quiet_end = self.quiet_end.time().toString("HH:mm")
        g.daily_limit = self.daily_limit.value()
        g.check_updates = self.check_updates.isChecked()
        g.screen_permission = self.screen.currentData() or "approve"
        g.web_permission = self.web.currentData() or "approve"
        g.web_search = self.web_search.isChecked()
        g.dev_mode = self.dev_mode.isChecked()
        g.theme = self.theme.currentData() or "retro"
        if g.to_dict() == previous:
            return
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            for key, value in previous.items():
                setattr(g, key, value)
            QMessageBox.warning(self, "방부", str(e))
            self._fill()
            return
        self._refresh_usage()
        self.general_changed.emit()

    def _toggle_autostart(self, on: bool) -> None:
        try:
            autostart.set_enabled(on)
        except OSError as e:
            QMessageBox.warning(self, "방부", f"자동 실행을 바꾸지 못했어요: {e}")
            self.autostart.blockSignals(True)
            self.autostart.setChecked(autostart.is_enabled())
            self.autostart.blockSignals(False)

    def _open_logs(self) -> None:
        folder = Path("data/logs")   # 사용자 폴더 기준 (.exe: %LOCALAPPDATA%\BangbooButler\data\logs)
        folder.mkdir(parents=True, exist_ok=True)
        try:
            default_opener(folder.resolve())
        except OSError as e:
            QMessageBox.warning(self, "방부", f"폴더를 열지 못했어요: {e}")


# ── 목소리 (TTS) ─────────────────────────────────────────
class VoiceTab(QWidget):
    """말소리('웅나나!')를 실제 소리로. 뜻(자막)은 읽지 않음."""
    tts_changed = Signal()
    preview_requested = Signal()
    cache_clear_requested = Signal()

    def __init__(self, settings: Settings, list_windows_voices: Callable[[], list[tuple[str, bool]]],
                 list_edge_voices: Callable[[], list[tuple[str, str]]] | None = None):
        super().__init__()
        self.settings = settings
        self.list_windows_voices = list_windows_voices
        self.list_edge_voices = list_edge_voices
        self._voices_loaded = False              # 지금 엔진의 목록을 불러왔는지
        self._windows_voices: list[tuple[str, bool]] | None = None
        self._edge_voices: list[tuple[str, str]] | None = None   # Edge에서 받은 목록 (못 받으면 기본 3개)

        self.enabled = QCheckBox("말소리를 소리로 내기 (웅나나!, 냐옹 …)")
        note = QLabel("뜻(한국어 자막)은 읽지 않고 말풍선으로만 보여 줘요. "
                      "Edge 음성을 써도 바깥으로 나가는 건 '웅나나!' 같은 말소리뿐이에요.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        self.engine = QComboBox()
        for key, label in ENGINES.items():
            self.engine.addItem(label, key)
        self.voice = QComboBox()
        self.refresh_voices = QPushButton("목록 새로고침")
        self.refresh_voices.clicked.connect(lambda: self._load_voices(force=True))
        voice_row = QHBoxLayout()
        voice_row.addWidget(self.voice, 1)
        voice_row.addWidget(self.refresh_voices)
        self.voice_note = QLabel()
        self.voice_note.setWordWrap(True)
        self.voice_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        self.length = QComboBox()
        for key, label in LENGTHS.items():
            self.length.addItem(label, key)
        self.volume = self._slider(0, 100)
        self.pitch = self._slider(-50, 50)
        self.speed = self._slider(-50, 50)
        self.mute_fullscreen = QCheckBox("게임·영상 같은 전체 화면일 때는 소리 끄기")
        self.mute_dnd = QCheckBox("방해 금지일 때는 소리 끄기")
        alarm_note = QLabel("일정 알림(⏰)은 부탁하신 거라 이때도 소리를 내요.")
        alarm_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        self.preview = QPushButton("미리 듣기")
        self.preview.clicked.connect(self.preview_requested)
        clear = QPushButton("저장된 소리 지우기")
        clear.setToolTip("만든 소리는 다시 쓰려고 data\\tts_cache에 보관해요. 소리가 이상하면 지워 보세요.")
        clear.clicked.connect(self.cache_clear_requested)
        self.status = QLabel()
        self.status.setWordWrap(True)

        form = QFormLayout()
        form.addRow("", self.enabled)
        form.addRow("", note)
        form.addRow("엔진", self.engine)
        form.addRow("음성", voice_row)
        form.addRow("", self.voice_note)
        form.addRow("길이", self.length)
        form.addRow("크기", self.volume)
        form.addRow("높이", self.pitch)
        form.addRow("빠르기", self.speed)
        form.addRow("", self.mute_fullscreen)
        form.addRow("", self.mute_dnd)
        form.addRow("", alarm_note)
        buttons = QHBoxLayout()
        buttons.addWidget(self.preview)
        buttons.addWidget(clear)
        buttons.addStretch()

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(buttons)
        layout.addWidget(self.status)
        layout.addStretch()

        self._fill()
        self.enabled.toggled.connect(self._save)
        self.engine.activated.connect(self._on_engine)
        self.voice.activated.connect(self._save)
        self.length.activated.connect(self._save)
        for s in (self.volume, self.pitch, self.speed):
            s.sliderReleased.connect(self._save)                     # 끌다가 놓을 때
            s.valueChanged.connect(lambda _v, s=s: None if s.isSliderDown() else self._save())   # 키보드·클릭
        self.mute_fullscreen.toggled.connect(self._save)
        self.mute_dnd.toggled.connect(self._save)

    @staticmethod
    def _slider(lo: int, hi: int):
        from PySide6.QtWidgets import QSlider
        s = QSlider(Qt.Orientation.Horizontal)
        s.setRange(lo, hi)
        s.setSingleStep(5)
        s.setPageStep(10)
        s.setTickPosition(QSlider.TickPosition.TicksBelow)
        s.setTickInterval(10 if hi - lo <= 100 else 25)
        s.valueChanged.connect(lambda v, s=s: s.setToolTip(f"{v:+d}" if lo < 0 else f"{v}"))
        return s

    def showEvent(self, event) -> None:
        if not self._voices_loaded:
            self._load_voices()
        super().showEvent(event)

    def _fill(self) -> None:
        t = self.settings.tts
        for w in (self.enabled, self.mute_fullscreen, self.mute_dnd):
            w.blockSignals(True)
        self.enabled.setChecked(t.enabled)
        self.mute_fullscreen.setChecked(t.mute_fullscreen)
        self.mute_dnd.setChecked(t.mute_dnd)
        for w in (self.enabled, self.mute_fullscreen, self.mute_dnd):
            w.blockSignals(False)
        self.engine.setCurrentIndex(max(0, self.engine.findData(t.engine)))
        self.length.setCurrentIndex(max(0, self.length.findData(t.length)))
        self.volume.setValue(t.volume)
        self.pitch.setValue(t.pitch)
        self.speed.setValue(t.speed)
        self._fill_voices()

    def _fill_voices(self) -> None:
        t = self.settings.tts
        self.voice.clear()
        if self.engine.currentData() == "edge":
            choices = self._edge_voices or list(EDGE_VOICES.items())
            for key, label in choices:
                self.voice.addItem(label, key)
            idx = self.voice.findData(t.voice or DEFAULT_EDGE_VOICE)
            if idx < 0 and t.voice:
                self.voice.addItem(t.voice, t.voice)
                idx = self.voice.count() - 1
            self.voice.setCurrentIndex(max(0, idx))
            extra = len(choices) - sum(1 for k, _ in choices if k.startswith("ko-"))
            self.voice_note.setText(
                "인터넷이 필요해요. 안 되면 Windows 음성으로 대신 말해요. "
                + (f"한국어 음성 외에 다국어 음성 {extra}개도 있지만 실험적이에요. "
                   "짧은 말소리를 못 읽어서 소리가 안 나거나 늦을 수 있어요."
                   if extra else "'목록 새로고침'을 누르면 한국어를 읽을 수 있는 다국어 음성도 불러와요."))
            return
        windows_voices = self._windows_voices
        self.voice.addItem("자동 (한국어 음성)", "")
        for name, korean in windows_voices or []:
            self.voice.addItem(f"{name}{'' if korean else '  (한국어 아님)'}", name)
        idx = self.voice.findData(t.voice)
        if idx < 0 and t.voice:                       # 목록을 아직 안 불렀어도 고른 음성은 보이게
            self.voice.addItem(t.voice, t.voice)
            idx = self.voice.count() - 1
        self.voice.setCurrentIndex(max(0, idx))
        if windows_voices is not None and not any(k for _, k in windows_voices):
            self.voice_note.setText("한국어 음성이 없어요. Windows 설정 → 시간 및 언어 → 음성 → '음성 추가'에서 "
                                    "한국어를 추가하면 더 자연스러워요.")
        else:
            self.voice_note.setText("높이를 올리면 조금 빨라지기도 해요 (캐릭터다운 소리).")

    def _load_voices(self, force: bool = False) -> None:
        if self._voices_loaded and not force:
            return
        edge = self.engine.currentData() == "edge"
        if edge and self.list_edge_voices is None:
            self._fill_voices()
            return
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            if edge:
                self._edge_voices = self.list_edge_voices() or None
            else:
                self._windows_voices = self.list_windows_voices()
            self._voices_loaded = True
            self.status.setText("")
        except Exception as e:   # TtsError 등: 목록만 못 불러온 것 (Edge는 기본 3개로)
            self.status.setText(f"⚠ 음성 목록을 불러오지 못했어요: {e}")
        finally:
            QGuiApplication.restoreOverrideCursor()
        self._fill_voices()

    def _on_engine(self, *_args) -> None:
        self.settings.tts.voice = ""                  # 엔진이 바뀌면 음성은 자동으로
        self._voices_loaded = False
        self._load_voices()
        self._save()

    def _save(self, *_args) -> None:
        t = self.settings.tts
        previous = t.to_dict()
        t.enabled = self.enabled.isChecked()
        t.engine = self.engine.currentData() or "windows"
        t.voice = self.voice.currentData() or ""
        t.length = self.length.currentData() or "short"
        t.volume = self.volume.value()
        t.pitch = self.pitch.value()
        t.speed = self.speed.value()
        t.mute_fullscreen = self.mute_fullscreen.isChecked()
        t.mute_dnd = self.mute_dnd.isChecked()
        if t.to_dict() == previous:
            return
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            for key, value in previous.items():
                setattr(t, key, value)
            QMessageBox.warning(self, "방부", str(e))
            self._fill()
            return
        self.tts_changed.emit()

    def show_result(self, ok: bool, message: str) -> None:
        self.status.setText("" if ok else f"⚠ {message}")


# ── 음성 명령 ────────────────────────────────────────────
class ListenTab(QWidget):
    """'방부야, ~해줘' — 호출어, 인식 모델, 민감도. 상태·방금 들은 말·마이크 소리 크기를 보여 줌."""
    listen_changed = Signal()

    def __init__(self, settings: Settings, mic_level: Callable[[], float] = lambda: 0.0):
        super().__init__()
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QProgressBar, QSlider
        self.settings = settings
        self.mic_level = mic_level

        self.enabled = QCheckBox("이름을 부르면 듣기 (\"방부야, 날씨 알려줘\")")
        note = QLabel("마이크 소리는 PC 안에서만 글자로 바꾸고 바로 버려요. 녹음 파일을 남기거나 밖으로 보내지 않아요. "
                      "이름으로 시작하는 말에만 반응해요.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        self.wake = QLineEdit()
        self.wake.setToolTip("쉼표로 여러 개 (최대 5개). 두 글자 이상. 예: 방부, 집사")
        self.model = QComboBox()
        for key, label in MODELS.items():
            self.model.addItem(f"{key} — {label}", key)
        model_note = QLabel("처음 켤 때 모델을 한 번 내려받아요 (인터넷 필요, data\\whisper_models에 저장).")
        model_note.setWordWrap(True)
        model_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")

        self.sensitivity = QSlider(Qt.Orientation.Horizontal)
        self.sensitivity.setRange(0, 100)
        self.sensitivity.setSingleStep(5)
        sens_note = QLabel("왼쪽: 시끄러운 곳(큰 소리만) · 오른쪽: 조용한 곳(작은 목소리도)")
        sens_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")
        self.follow_up = QSpinBox()
        self.follow_up.setRange(3, 30)
        self.follow_up.setSuffix(" 초 동안 이름 없이 다음 말 듣기")
        self.pause_fullscreen = QCheckBox("게임·영상 같은 전체 화면일 때는 듣지 않기 (CPU 아끼기)")

        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(8)
        self.status = QLabel("꺼져 있어요")
        self.status.setWordWrap(True)
        self.heard = QLabel("—")
        self.heard.setWordWrap(True)
        self.heard.setStyleSheet(f"color:{theme_accent()}; font-weight:700;")

        form = QFormLayout()
        form.addRow("", self.enabled)
        form.addRow("", note)
        form.addRow("호출어", self.wake)
        form.addRow("인식 모델", self.model)
        form.addRow("", model_note)
        form.addRow("민감도", self.sensitivity)
        form.addRow("", sens_note)
        form.addRow("이름만 불렀을 때", self.follow_up)
        form.addRow("", self.pause_fullscreen)
        form.addRow("마이크", self.meter)
        meter_note = QLabel("말할 때 막대가 절반을 넘어야 말소리로 알아들어요. 안 넘으면 민감도를 오른쪽으로 올리거나 "
                            "Windows 소리 설정에서 마이크 입력 크기를 키워 주세요.")
        meter_note.setWordWrap(True)
        meter_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")
        form.addRow("", meter_note)
        form.addRow("상태", self.status)
        form.addRow("방금 들은 말", self.heard)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addStretch()

        self._fill()
        self.enabled.toggled.connect(self._save)
        self.wake.editingFinished.connect(self._save)
        self.model.activated.connect(self._save)
        self.sensitivity.sliderReleased.connect(self._save)
        self.sensitivity.valueChanged.connect(lambda _v: None if self.sensitivity.isSliderDown() else self._save())
        self.follow_up.editingFinished.connect(self._save)
        self.pause_fullscreen.toggled.connect(self._save)

        self._meter_timer = QTimer(self)
        self._meter_timer.timeout.connect(lambda: self.meter.setValue(int(self.mic_level() * 100)))

    def showEvent(self, event) -> None:
        self.wake.setPlaceholderText(f"비우면 캐릭터 이름 ('{self.settings.character.name}')")
        self._meter_timer.start(100)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._meter_timer.stop()
        super().hideEvent(event)

    def _fill(self) -> None:
        li = self.settings.listen
        for w in (self.enabled, self.pause_fullscreen):
            w.blockSignals(True)
        self.enabled.setChecked(li.enabled)
        self.pause_fullscreen.setChecked(li.pause_fullscreen)
        for w in (self.enabled, self.pause_fullscreen):
            w.blockSignals(False)
        self.wake.setText(", ".join(li.wake_words))
        self.model.setCurrentIndex(max(0, self.model.findData(li.model)))
        self.sensitivity.blockSignals(True)
        self.sensitivity.setValue(li.sensitivity)
        self.sensitivity.blockSignals(False)
        self.follow_up.setValue(li.follow_up)

    def _save(self, *_args) -> None:
        li = self.settings.listen
        previous = li.to_dict()
        raw = [w for w in self.wake.text().split(",") if w.strip()]
        bad = [w.strip() for w in raw if wake_word_problem(w)]
        if bad:
            QMessageBox.warning(self, "방부", f"'{bad[0]}': {wake_word_problem(bad[0])}")
        li.wake_words = clean_wake_words(raw)
        li.enabled = self.enabled.isChecked()
        li.model = self.model.currentData() or "small"
        li.sensitivity = self.sensitivity.value()
        li.follow_up = self.follow_up.value()
        li.pause_fullscreen = self.pause_fullscreen.isChecked()
        self.wake.setText(", ".join(li.wake_words))
        if li.to_dict() == previous:
            return
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            for key, value in previous.items():
                setattr(li, key, value)
            QMessageBox.warning(self, "방부", str(e))
            self._fill()
            return
        self.listen_changed.emit()

    def set_status(self, text: str) -> None:
        self.status.setText(text)

    def set_heard(self, text: str) -> None:
        self.heard.setText(text or "—")


# ── MCP ──────────────────────────────────────────────────
class McpServerDialog(QDialog):
    """MCP 서버 하나 추가·고치기. 환경 변수 값(토큰)은 자격 증명 관리자에 저장하고 화면엔 가려서 보여 준다."""

    def __init__(self, parent, cfg: McpServerConfig | None, secrets: SecretStore, taken: set[str]):
        super().__init__(parent)
        self.setWindowTitle("MCP 서버" + (" 고치기" if cfg else " 추가"))
        self.setMinimumWidth(560)
        self.secrets = secrets
        self.original = cfg
        self.taken = taken
        self.name = QLineEdit(cfg.name if cfg else "")
        self.name.setPlaceholderText("영문 이름 (예: github, filesystem)")
        self.command = QLineEdit(cfg.command if cfg else "")
        self.command.setPlaceholderText("실행할 프로그램 (예: npx, uvx, python)")
        self.args = QPlainTextEdit("\n".join(cfg.args) if cfg else "")
        self.args.setPlaceholderText("인자 — 한 줄에 하나\n예)\n-y\n@modelcontextprotocol/server-filesystem\nC:\\Users\\나\\Documents")
        self.args.setFixedHeight(110)
        self.env = QPlainTextEdit("\n".join(f"{k}=" for k in (cfg.env_keys if cfg else [])))
        self.env.setPlaceholderText("환경 변수 — 한 줄에 KEY=값 (예: GITHUB_TOKEN=ghp_...)")
        self.env.setFixedHeight(80)
        env_note = QLabel("값은 Windows 자격 증명 관리자에 저장돼요. 이미 저장된 값은 'KEY='로 보이고, 비워 두면 그대로 둬요. "
                          "줄을 지우면 그 값도 지워요.")
        env_note.setWordWrap(True)
        env_note.setStyleSheet(f"color:{theme.current().quiet}; font-size:11px")
        self.permission = QComboBox()
        for key, label in PERMISSIONS.items():
            self.permission.addItem(label, key)
        self.permission.setCurrentIndex(max(0, self.permission.findData(cfg.permission if cfg else "approve")))
        self.enabled = QCheckBox("켜기")
        self.enabled.setChecked(cfg.enabled if cfg else True)
        self.auto_readonly = QCheckBox("서버가 '읽기만 함'이라고 밝힌 도구는 허락 없이 (알리고 실행)")
        self.auto_readonly.setChecked(cfg.auto_readonly if cfg else True)

        form = QFormLayout()
        form.addRow("이름", self.name)
        form.addRow("명령", self.command)
        form.addRow("인자", self.args)
        form.addRow("환경 변수", self.env)
        form.addRow("", env_note)
        form.addRow("도구 쓸 때", self.permission)
        form.addRow("", self.auto_readonly)
        form.addRow("", self.enabled)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
        self.result_cfg: McpServerConfig | None = None

    def _accept(self) -> None:
        name = clean_server_name(self.name.text())
        if not name:
            QMessageBox.warning(self, "방부", "이름은 영문·숫자로 지어 주세요 (도구 이름 앞에 붙어요).")
            return
        if name in self.taken and (self.original is None or name != self.original.name):
            QMessageBox.warning(self, "방부", f"'{name}' 이름이 이미 있어요.")
            return
        if not self.command.text().strip():
            QMessageBox.warning(self, "방부", "실행할 명령을 적어 주세요.")
            return
        env: dict[str, str] = {}
        for line in self.env.toPlainText().splitlines():
            if "=" not in line.strip():
                continue
            key, value = line.split("=", 1)
            if key.strip():
                env[key.strip()] = value.strip()
        old_name = self.original.name if self.original else name
        old_keys = set(self.original.env_keys) if self.original else set()
        try:
            for key, value in env.items():
                if value:
                    self.secrets.set(name, key, value)
                elif name != old_name and (old := self.secrets.get(old_name, key)) is not None:
                    self.secrets.set(name, key, old)          # 이름을 바꿨으면 저장된 값도 옮김
            for key in old_keys - set(env) | (old_keys if name != old_name else set()):
                self.secrets.delete(old_name, key)
        except Exception as e:   # keyring 백엔드 없음 등
            QMessageBox.warning(self, "방부", f"토큰을 저장하지 못했어요: {e}")
            return
        # '명령' 칸에 'npx -y 패키지 폴더'를 한 줄로 다 넣었으면 알아서 나눔
        command, args = split_command(self.command.text(),
                                      [a.strip() for a in self.args.toPlainText().splitlines() if a.strip()])
        self.result_cfg = McpServerConfig(
            name=name, command=command, args=args,
            env_keys=sorted(env), enabled=self.enabled.isChecked(), permission=self.permission.currentData(),
            cwd=self.original.cwd if self.original else "",
            auto_readonly=self.auto_readonly.isChecked(),
        )
        self.accept()


class McpTab(QWidget):
    """MCP 서버 목록: 추가·고치기·지우기·다시 연결, Claude Desktop 설정 가져오기. 서버마다 상태·도구 수."""
    mcp_changed = Signal()            # 설정이 바뀜 → 앱이 연결을 맞춤
    reconnect_requested = Signal()
    easy_connect_requested = Signal(str)   # 프리셋 id → 앱이 연결 창을 띄움 (연결되면 알려 주는 것까지 앱이 함)

    def __init__(self, settings: Settings, manager: McpManager):
        super().__init__()
        self.settings = settings
        self.manager = manager
        intro = QLabel(
            "MCP 서버를 연결하면 그 서버의 도구(파일, GitHub, 메모 앱 등)를 방부가 쓸 수 있어요. "
            "서버는 이 PC에서 실행되는 프로그램이라 <b>믿을 수 있는 것만</b> 추가해 주세요. "
            "기본은 도구를 쓸 때마다 허락을 받아요.")
        intro.setWordWrap(True)
        # ① 연결된 프로그램: 이미 연결한 것만 (고치기·지우기·다시 연결)
        connected_title = QLabel("<b>연결된 프로그램</b>")
        self.empty = QLabel("아직 연결한 프로그램이 없어요. 아래 '연결할 수 있는 프로그램'에서 골라 보세요. "
                            "방부에게 그냥 부탁해도 돼요 (연결이 필요하면 방부가 먼저 물어봐요).")
        self.empty.setWordWrap(True)
        self.empty.setStyleSheet(f"color:{theme.current().quiet}")
        self.list = QListWidget()
        self.list.setMaximumHeight(150)
        self.list.itemDoubleClicked.connect(lambda _i: self._edit())
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setStyleSheet(f"color:{theme.current().quiet}")
        self.list.currentRowChanged.connect(lambda _r: self._show_detail())
        self.manage = QWidget()
        buttons = QHBoxLayout(self.manage)
        buttons.setContentsMargins(0, 0, 0, 0)
        for text, slot in (("고치기", self._edit), ("지우기", self._remove), ("다시 연결", self._reconnect)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            buttons.addWidget(b)
        buttons.addStretch()

        # ② 연결할 수 있는 프로그램: 카드 (추천 '내 PC 폴더'가 맨 앞). 예전 '쉽게 연결하기 ▾' 메뉴를 합침
        catalog_title = QLabel("<b>연결할 수 있는 프로그램</b>")
        cards_row = QHBoxLayout()
        self.cards: dict[str, dict] = {}
        for info in catalog_cards(self.settings.mcp.servers):
            frame, parts = self._build_card(info.preset_id, info.recommended)
            self.cards[info.preset_id] = parts
            cards_row.addWidget(frame, 1)
        other = QHBoxLayout()
        other_label = QLabel("그 밖의 프로그램:")
        other_label.setStyleSheet(f"color:{theme.current().quiet}")
        other.addWidget(other_label)
        for text, slot in (("직접 추가", self._add), ("Claude Desktop에서 가져오기", self._import)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            other.addWidget(b)
        other.addStretch()

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addSpacing(6)
        layout.addWidget(connected_title)
        layout.addWidget(self.empty)
        layout.addWidget(self.list)
        layout.addWidget(self.manage)
        layout.addWidget(self.detail)
        layout.addSpacing(10)
        layout.addWidget(catalog_title)
        layout.addLayout(cards_row)
        layout.addLayout(other)

        # 반대 방향: 다른 AI 앱이 방부의 문서 검색을 쓰게 (방부 MCP 서버)
        serve_title = QLabel("<b>다른 AI 앱에서 방부 쓰기</b>")
        serve_note = QLabel(
            "Claude Desktop·Claude Code 같은 AI 앱이 방부가 색인해 둔 문서를 찾아 읽을 수 있게 해요. "
            "읽기만 하는 도구 4개(문서 검색·문서 목록·문서 읽기·알림 목록)만 내주고, "
            "찾은 내용은 그 AI 앱을 거쳐 해당 회사(예: Anthropic)로 전달돼요.")
        serve_note.setWordWrap(True)
        serve_note.setStyleSheet(f"color:{theme.current().quiet}")
        serve_buttons = QHBoxLayout()
        for text, slot in (("Claude Desktop에 추가", self._register_claude_desktop),
                           ("설정 문구 복사", self._copy_server_config),
                           ("Claude Code 명령 복사", self._copy_claude_code)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            serve_buttons.addWidget(b)
        serve_buttons.addStretch()
        layout.addSpacing(12)
        layout.addWidget(serve_title)
        layout.addWidget(serve_note)
        layout.addLayout(serve_buttons)
        layout.addStretch()
        self.refresh()

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)

    def _build_card(self, preset_id: str, recommended: bool) -> tuple[QFrame, dict]:
        """'연결할 수 있는 프로그램' 카드 하나. 글자·버튼은 _update_cards가 채움."""
        t = theme.current()
        frame = QFrame()
        frame.setObjectName(f"mcpCard_{preset_id}")
        color = t.accent if recommended else t.quiet
        frame.setStyleSheet(f"QFrame#mcpCard_{preset_id} {{ border: 2px solid {color}; border-radius: 10px; }}")
        title, body, note = QLabel(), QLabel(), QLabel()
        body.setWordWrap(True)
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{t.quiet}")
        button = QPushButton()
        button.clicked.connect(lambda _=False, pid=preset_id: self.easy_connect_requested.emit(pid))
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button)
        box = QVBoxLayout(frame)
        box.addWidget(title)
        box.addWidget(body)
        box.addWidget(note)
        box.addStretch()
        box.addLayout(row)
        return frame, {"title": title, "body": body, "note": note, "button": button}

    def _update_cards(self) -> None:
        quiet = theme.current().quiet
        icons = {"folder": "📁", "github": "🐙", "notion": "📝"}
        for info in catalog_cards(self.settings.mcp.servers):
            parts = self.cards.get(info.preset_id)
            if parts is None:
                continue
            tag = "추천 · 가장 많이 써요" if info.recommended else ""
            if info.connected_as:
                tag = (tag + " · " if tag else "") + f"'{info.connected_as}'(으)로 연결됨"
            parts["title"].setText(f"<b>{icons.get(info.preset_id, '🔌')} {html.escape(info.title)}</b>"
                                   + (f"<br><span style='color:{quiet}'>{html.escape(tag)}</span>" if tag else ""))
            parts["body"].setText(html.escape(info.summary) + "<br>예: " +
                                  " · ".join(f"“{html.escape(e)}”" for e in info.examples))
            parts["note"].setText(info.note)
            parts["button"].setText(info.button)
            parts["button"].setEnabled(info.button_enabled)

    def _register_claude_desktop(self) -> None:
        from logic_core.mcp import claude_desktop_config_path
        from logic_core.mcp_server import register_in_claude_desktop
        path = claude_desktop_config_path()
        if not self.settings.rag.enabled or not self.settings.rag.folders:
            QMessageBox.information(self, "방부", "먼저 '문서 검색' 탭에서 문서 폴더를 등록해 주세요. "
                                                  "방부 서버는 그 색인을 다른 AI 앱에 내줘요.")
        answer = QMessageBox.question(
            self, "방부", f"Claude Desktop 설정 파일에 방부 서버를 추가할까요?\n\n{path}\n\n"
                          "다른 서버 설정은 그대로 두고, 바꾸기 전 파일은 .bak으로 남겨 둬요.\n\n"
                          "Claude Desktop이 켜져 있으면 먼저 트레이에서 완전히 종료해 주세요. "
                          "켜진 채로 두면 Claude가 설정을 다시 저장하면서 방금 넣은 내용을 덮어쓸 수 있어요.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            path, existed = register_in_claude_desktop(path)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "방부", str(e))
            return
        QMessageBox.information(self, "방부", ("이미 있던 방부 서버 설정을 새로 고쳤어요." if existed else "방부 서버를 추가했어요.")
                                + "\nClaude Desktop을 완전히 껐다 켜면(트레이에서 종료) 도구 목록에 'bangboo'가 보여요.")

    def _copy_server_config(self) -> None:
        from logic_core.mcp_server import config_snippet
        QGuiApplication.clipboard().setText(config_snippet())
        QMessageBox.information(self, "방부", "MCP 설정 문구를 복사했어요. Cursor 등 다른 앱의 MCP 설정에 붙여 넣으세요.")

    def _copy_claude_code(self) -> None:
        from logic_core.mcp_server import claude_code_command
        QGuiApplication.clipboard().setText(claude_code_command())
        QMessageBox.information(self, "방부", "명령을 복사했어요. 터미널에 붙여 넣어 실행하면 Claude Code에 방부가 등록돼요.")

    def refresh(self) -> None:
        row = self.list.currentRow()
        self.list.clear()
        for cfg in self.settings.mcp.servers:
            state = self.manager.summary(cfg.name) if cfg.enabled else "꺼 둠"
            self.list.addItem(f"{cfg.name}  —  {state}")
        if self.list.count():
            self.list.setCurrentRow(min(max(row, 0), self.list.count() - 1))
        has = self.list.count() > 0
        self.list.setVisible(has)                       # 비었으면 빈 상자 대신 안내 한 줄
        self.manage.setVisible(has)
        self.empty.setVisible(not has)
        self._update_cards()
        self._show_detail()

    def _show_detail(self) -> None:
        cfg = self._current()
        if cfg is None:
            self.detail.setText("")
            return
        tools = self.manager.all_tools().get(cfg.name, [])
        shown = ", ".join(t.split("__", 1)[-1] for t in tools[:12]) + (" …" if len(tools) > 12 else "")
        self.detail.setText(
            f"<b>명령</b>: {html.escape(cfg.command)} {html.escape(' '.join(cfg.args))}<br>"
            f"<b>환경 변수</b>: {html.escape(', '.join(cfg.env_keys) or '없음')} · <b>권한</b>: {PERMISSIONS[cfg.permission]}<br>"
            f"<b>도구</b>: {html.escape(shown) or '—'}")

    def _current(self) -> McpServerConfig | None:
        row = self.list.currentRow()
        servers = self.settings.mcp.servers
        return servers[row] if 0 <= row < len(servers) else None

    def _save(self, previous: list[McpServerConfig]) -> None:
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            self.settings.mcp.servers = previous
            QMessageBox.warning(self, "방부", str(e))
        else:
            self.mcp_changed.emit()
        self.refresh()

    def _add(self) -> None:
        dlg = McpServerDialog(self, None, self.manager.secrets, {s.name for s in self.settings.mcp.servers})
        if dlg.exec() and dlg.result_cfg:
            previous = list(self.settings.mcp.servers)
            self.settings.mcp.servers.append(dlg.result_cfg)
            self._save(previous)

    def _edit(self) -> None:
        cfg = self._current()
        if cfg is None:
            return
        dlg = McpServerDialog(self, cfg, self.manager.secrets, {s.name for s in self.settings.mcp.servers})
        if dlg.exec() and dlg.result_cfg:
            previous = list(self.settings.mcp.servers)
            self.settings.mcp.servers[self.list.currentRow()] = dlg.result_cfg
            self._save(previous)

    def _remove(self) -> None:
        cfg = self._current()
        if cfg is None:
            return
        if QMessageBox.question(self, "방부", f"'{cfg.name}' 서버를 지울까요? 저장된 토큰도 같이 지워요.") \
                != QMessageBox.StandardButton.Yes:
            return
        for key in cfg.env_keys:
            self.manager.secrets.delete(cfg.name, key)
        previous = list(self.settings.mcp.servers)
        self.settings.mcp.servers = [s for s in self.settings.mcp.servers if s.name != cfg.name]
        self._save(previous)

    def _import(self) -> None:
        path = claude_desktop_config_path()
        if not path.exists():
            picked, _ = QFileDialog.getOpenFileName(self, "claude_desktop_config.json 고르기", str(Path.home()),
                                                    "JSON (*.json)")
            if not picked:
                return
            path = Path(picked)
        try:
            found, skipped = import_claude_desktop(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "방부", f"설정 파일을 읽지 못했어요: {e}")
            return
        have = {s.name for s in self.settings.mcp.servers}
        new = [(c, env) for c, env in found if c.name not in have]
        if not new:
            QMessageBox.information(self, "방부", "새로 가져올 서버가 없어요." + ("\n" + "\n".join(skipped) if skipped else ""))
            return
        names = ", ".join(c.name for c, _ in new)
        if QMessageBox.question(self, "방부", f"{len(new)}개 서버를 가져올까요?\n{names}\n\n"
                                "가져온 서버는 도구를 쓸 때마다 허락을 받아요. 토큰은 자격 증명 관리자로 옮겨요."
                                + ("\n\n건너뜀:\n" + "\n".join(skipped) if skipped else "")) \
                != QMessageBox.StandardButton.Yes:
            return
        try:
            for cfg, env in new:
                for key, value in env.items():
                    self.manager.secrets.set(cfg.name, key, value)
        except Exception as e:
            QMessageBox.warning(self, "방부", f"토큰을 저장하지 못했어요: {e}")
            return
        previous = list(self.settings.mcp.servers)
        self.settings.mcp.servers += [c for c, _ in new]
        self._save(previous)

    def _reconnect(self) -> None:
        self.reconnect_requested.emit()
        self.detail.setText("다시 연결하고 있어요… 잠시 뒤 목록이 바뀌어요.")