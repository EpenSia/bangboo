"""화면 구석에 떠 있는 방부 캐릭터 창 (레트로 HUD 스타일의 커스텀 QPainter)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMovie, QPainter, QPalette, QPixmap, QStandardItem, QStandardItemModel
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QCompleter, QLabel, QLineEdit, QMenu, QVBoxLayout, QWidget

from desktop.arcade_widgets import BangbooHudDock, ChamferedBubble, ChamferedInputFrame
from desktop.ui_logic import (
    InputHistory, UiPrefs, attach_placeholder, bubble_duration_ms, bubble_html, default_position,
    find_character_image, notice_html, outgoing_text, valid_position,
)
from logic_core.logs import get_logger

log = get_logger(__name__)
WINDOW_SIZE = (306, 424)
CHARACTER_SIZE = 152
BUBBLE_AREA_HEIGHT = 186
INPUT_AREA_HEIGHT = 44
INPUT_PLACEHOLDER = "말 걸기 · /로 명령어 (↑↓ 기록)"
COMPLETER_MIN_WIDTH = 440
DRAG_THRESHOLD = 5

BADGE_STYLE = ("QLabel { background: #2F5E5A; color: #FFFDF5; border-radius: 9px; padding: 2px 7px; "
               "font-size: 12px; font-weight: bold; }")


class HistoryLineEdit(QLineEdit):
    """↑/↓로 예전에 보낸 말을 다시 불러오는 입력창. '/'를 치면 명령어 자동완성 목록이 뜬다."""

    submit_requested = Signal()   # 인자가 필요 없는 명령을 목록에서 고르면 바로 보내기
    backspace_on_empty = Signal()  # 빈 칸에서 Backspace → 붙인 파일 빼기

    def __init__(self, history: InputHistory):
        super().__init__()
        self._needs_args: set[str] = set()
        self.history = history
        self.just_completed = False   # 자동완성 목록에서 고른 Enter가 바로 '보내기'까지 되지 않게
        self._model = QStandardItemModel(self)
        self.completer_ = QCompleter(self._model, self)
        self.completer_.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer_.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.completer_.setCompletionRole(Qt.ItemDataRole.EditRole)    # 맞춰 보는 건 명령 이름
        self.completer_.setMaxVisibleItems(9)
        self.completer_.popup().setMinimumWidth(COMPLETER_MIN_WIDTH)
        self.completer_.activated[str].connect(self._on_completed)
        self.setCompleter(self.completer_)

    def set_commands(self, rows: list[tuple[str, str]], needs_args: set[str] | None = None) -> None:
        """자동완성 항목 바꾸기: (입력될 글, 목록에 보일 글). needs_args: 고른 뒤 인자를 더 쓰는 명령."""
        self._model.clear()
        self._needs_args = set(needs_args or ())
        for insert, shown in rows:
            item = QStandardItem(shown)
            item.setData(insert, Qt.ItemDataRole.EditRole)
            item.setData(shown, Qt.ItemDataRole.DisplayRole)
            item.setToolTip(shown)
            self._model.appendRow(item)

    def _on_completed(self, text: str) -> None:
        self.just_completed = True   # 같은 Enter로 returnPressed가 와도 무시
        QTimer.singleShot(0, lambda: self._after_completed(text))

    def _after_completed(self, text: str) -> None:
        self.just_completed = False
        if text in self._needs_args:
            self.setText(text + " ")      # 인자를 이어서 쓰게 (예: /focus 50)
            self.end(False)
        else:
            self.setText(text)
            self.submit_requested.emit()  # 인자가 필요 없으면 고르는 순간 실행

    def mousePressEvent(self, event) -> None:
        window = self.window()
        window.raise_()
        window.activateWindow()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if self.completer_.popup().isVisible():   # 목록이 떠 있으면 ↑↓·Enter는 목록 고르기
            super().keyPressEvent(event)
            return
        if event.key() == Qt.Key.Key_Up:
            self.setText(self.history.previous(self.text()))
            self.end(False)
            return
        if event.key() == Qt.Key.Key_Down:
            self.setText(self.history.next(self.text()))
            self.end(False)
            return
        if event.key() == Qt.Key.Key_Backspace and not self.text():
            self.backspace_on_empty.emit()
            return
        super().keyPressEvent(event)


def load_pixmap(path: Path, size: int) -> QPixmap:
    if path.suffix.lower() == ".svg":
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        QSvgRenderer(str(path)).render(painter, QRectF(0, 0, size, size))
        painter.end()
        return pixmap
    return QPixmap(str(path)).scaled(
        size, size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )


def load_movie(path: Path, size: int) -> QMovie:
    movie = QMovie(str(path))
    movie.jumpToFrame(0)
    frame = movie.currentImage().size()
    if frame.width() > 0 and frame.height() > 0:
        movie.setScaledSize(frame.scaled(QSize(size, size), Qt.AspectRatioMode.KeepAspectRatio))
    movie.setCacheMode(QMovie.CacheMode.CacheAll)
    return movie


def dropped_local_files(event) -> list[str]:
    """끌어 온 것 중 내 PC의 파일·폴더 경로만 (웹 주소 등은 뺌)."""
    md = event.mimeData()
    if md is None or not md.hasUrls():
        return []
    return [u.toLocalFile() for u in md.urls() if u.isLocalFile()]


class CharacterWindow(QWidget):
    message_sent = Signal(str)
    files_dropped = Signal(list)       # 끌어다 놓은 파일 경로들 → 앱이 확인해서 붙임
    attachments_cleared = Signal()     # 붙인 파일 빼기
    busy_changed = Signal(bool)   # 대화 기록 창의 입력칸도 같이 막고 풀게
    menu_requested = Signal(QPoint)

    def __init__(self, prefs_path: str | Path = "data/ui.json"):
        super().__init__()
        self.prefs_path = Path(prefs_path)
        self._pixmaps: dict[str, QPixmap] = {}
        self._movie: QMovie | None = None
        self._emotion = "neutral"
        self._press_pos: QPoint | None = None
        self._drag_offset: QPoint | None = None
        self._dragging = False
        self.busy = False
        self.attach_names: list[str] = []
        self.setAcceptDrops(True)

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(*WINDOW_SIZE)
        self._screen_hooked = False
        self._watch_focus = False

        # 1) 커스텀 QPainter 대각선 말풍선 영역
        bubble_area = QWidget()
        bubble_area.setFixedHeight(BUBBLE_AREA_HEIGHT)
        bubble_layout = QVBoxLayout(bubble_area)
        bubble_layout.setContentsMargins(0, 0, 0, 0)
        bubble_layout.addStretch()
        self.bubble = ChamferedBubble()
        self.bubble.setMaximumWidth(WINDOW_SIZE[0] - 12)
        self.bubble.hide()
        bubble_layout.addWidget(self.bubble)

        # 2) 캐릭터 + 좌상단 상태 배지
        self.character = QLabel()
        self.character.setFixedSize(CHARACTER_SIZE, CHARACTER_SIZE)
        self.character.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.character.setCursor(Qt.CursorShape.PointingHandCursor)
        self.character.setToolTip("클릭: 말 걸기 / 끌기: 옮기기 / 우클릭: 메뉴")

        self.badge = QLabel(self.character)
        self.badge.setStyleSheet(BADGE_STYLE)
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.badge.hide()

        # 3) 캐릭터 발밑 전술 HUD 바
        self.hud_dock = BangbooHudDock()
        self.hud_dock.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        # 4) 대각선 컷팅 터미널 입력창 영역
        input_area = QWidget()
        input_area.setFixedHeight(INPUT_AREA_HEIGHT)
        input_layout = QVBoxLayout(input_area)
        input_layout.setContentsMargins(2, 0, 2, 2)
        self.history = InputHistory()
        self.input = HistoryLineEdit(self.history)
        self.input.setPlaceholderText(INPUT_PLACEHOLDER)
        self.input.returnPressed.connect(self._send)
        self.input.submit_requested.connect(self._send)
        self.input.backspace_on_empty.connect(self._clear_attachments)
        self.input.setAcceptDrops(False)    # 파일을 입력칸에 놓아도 경로 글자가 아니라 '붙이기'로 (창이 받음)
        self.input_frame = ChamferedInputFrame(self.input)
        self.input_frame.hide()
        input_layout.addWidget(self.input_frame)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 8)
        layout.setSpacing(2)
        layout.addWidget(bubble_area)
        layout.addWidget(self.character, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self.hud_dock, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(input_area)

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.bubble.hide)

        self.set_emotion("neutral")
        self._restore_position()

    # ── 표정 ──────────────────────────────────────────────
    def set_emotion(self, emotion: str) -> None:
        self._emotion = emotion
        self._set_emotion_image(emotion)
        self.hud_dock.set_emotion(emotion)

    def _set_emotion_image(self, emotion: str) -> None:
        path = find_character_image(emotion)
        if path is None:
            self._stop_movie()
            self.character.setText("(그림 없음)")
            return
        if path.suffix.lower() == ".gif":
            self._stop_movie()
            self._movie = load_movie(path, CHARACTER_SIZE)
            self.character.setMovie(self._movie)
            self._movie.start()
            return
        self._stop_movie()
        key = str(path)
        if key not in self._pixmaps:
            self._pixmaps[key] = load_pixmap(path, CHARACTER_SIZE)
        self.character.setPixmap(self._pixmaps[key])

    def reload_appearance(self) -> None:
        self._pixmaps.clear()
        self.set_emotion(self._emotion)

    def _stop_movie(self) -> None:
        if self._movie is not None:
            self._movie.stop()
            self.character.clear()
            self._movie.deleteLater()
            self._movie = None

    # ── 말풍선 & 테마 ─────────────────────────────────────
    def set_badge(self, text: str) -> None:
        if not text:
            if self.badge.isVisible():
                self.badge.hide()
            return
        if self.badge.text() != text:
            self.badge.setText(text)
            self.badge.adjustSize()
        if not self.badge.isVisible():
            self.badge.move(2, 2)
            self.badge.show()
            self.badge.raise_()

    def apply_theme(self, t, scanlines: str = "") -> None:
        self._theme = t
        is_retro = t.id == "retro"
        self.bubble.set_retro(is_retro, t.shadow)
        self.input_frame.set_retro(is_retro)
        self.badge.setStyleSheet(t.badge)
        self.hud_dock.setVisible(t.mood_chip)

        pal = self.input.palette()
        pal.setColor(QPalette.ColorRole.PlaceholderText, QColor("#7E8490" if is_retro else "#8A8F98"))
        self.input.setPalette(pal)

        self._set_float(t.float_idle)
        if self.bubble.isVisible():
            self.bubble.hide()

    def _set_float(self, on: bool) -> None:
        anim = getattr(self.character, "_float", None)
        if anim is not None:
            anim.stop()
            self.character._float = None
            if getattr(self.character, "_float_base", None) is not None:
                self.character.move(self.character._float_base)
        if not on:
            return
        QTimer.singleShot(300, self._start_float)

    def _start_float(self) -> None:
        if getattr(self.character, "_float", None) is not None or not getattr(self, "_theme", None) \
                or not self._theme.float_idle or not self.isVisible():
            return
        base = self.character.pos()
        if base.x() <= 0 and base.y() <= 0:
            return
        anim = QPropertyAnimation(self.character, b"pos", self)
        anim.setDuration(2200)
        anim.setKeyValueAt(0.0, base)
        anim.setKeyValueAt(0.5, base - QPoint(0, 6))
        anim.setKeyValueAt(1.0, base)
        anim.setEasingCurve(QEasingCurve.Type.InOutSine)
        anim.setLoopCount(-1)
        self.character._float = anim
        self.character._float_base = base
        anim.start()

    def say(self, speech: str, subtitle: str, emotion: str | None = None) -> None:
        if emotion:
            self.set_emotion(emotion)
        self._show_bubble(bubble_html(speech, subtitle), bubble_duration_ms(subtitle))

    def show_notice(self, text: str) -> None:
        self._show_bubble(notice_html(text), bubble_duration_ms(text))

    def show_thinking(self, speech: str = "웅나…?") -> None:
        self.hide_timer.stop()
        self.bubble.setText(bubble_html(speech, "생각하는 중이에요…"))
        self.bubble.show()

    def _show_bubble(self, html_text: str, duration_ms: int) -> None:
        self.bubble.setText(html_text)
        self.bubble.show()
        self.hide_timer.start(duration_ms)

    # ── 입력 ──────────────────────────────────────────────
    def open_input(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.input_frame.show()
        self.input.setFocus()
        QTimer.singleShot(50, lambda: self.input_frame.isVisible() and self.input.setFocus())

    def toggle_input(self) -> None:
        if self.input_frame.isVisible():
            self.input_frame.hide()
        else:
            self.open_input()

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.input.setEnabled(not busy)
        self.busy_changed.emit(busy)
        if not busy:
            self.input.setFocus()

    def set_commands(self, rows: list[tuple[str, str]], needs_args: set[str] | None = None) -> None:
        """'/' 자동완성 목록 (개발자 모드를 켜고 끄면 다시 부름)."""
        self.input.set_commands(rows, needs_args)

    def _send(self) -> None:
        if self.input.just_completed:   # 목록에서 고른 Enter는 _after_completed가 처리
            return
        text = outgoing_text(self.input.text(), bool(self.attach_names))
        if text is None or self.busy:
            return
        if text:
            self.history.add(text)
        self.input.clear()
        self.message_sent.emit(text)    # 파일만 붙이고 빈 Enter면 '' (앱이 '요약'으로 바꿈)

    # ── 파일 끌어다 놓기 ──────────────────────────────────
    def set_attachments(self, names: list[str]) -> None:
        """붙인 파일 표시: 입력칸 안내 문구와 풍선 도움말."""
        self.attach_names = list(names)
        self.input.setPlaceholderText(attach_placeholder(self.attach_names, INPUT_PLACEHOLDER, short=True))
        self.input.setToolTip("붙인 파일:\n" + "\n".join(self.attach_names) + "\n(빈 칸에서 Backspace: 빼기)"
                              if self.attach_names else "")

    def _clear_attachments(self) -> None:
        if self.attach_names:
            self.attachments_cleared.emit()

    def dragEnterEvent(self, event) -> None:
        if dropped_local_files(event):
            event.acceptProposedAction()
            self.show_notice("여기 놓으면 파일을 붙여 둘게요. 놓은 뒤 할 일을 말해 주세요!")

    def dropEvent(self, event) -> None:
        paths = dropped_local_files(event)
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.input_frame.hide()
        else:
            super().keyPressEvent(event)

    # ── 끌기 / 클릭 / 우클릭 ──────────────────────────────
    def _on_character(self, global_pos: QPoint) -> bool:
        local = self.character.mapFromGlobal(global_pos)
        return self.character.rect().contains(local)

    def mousePressEvent(self, event) -> None:
        gpos = event.globalPosition().toPoint()
        if not self._on_character(gpos):
            return super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = gpos
            self._drag_offset = gpos - self.frameGeometry().topLeft()
            self._dragging = False
        elif event.button() == Qt.MouseButton.RightButton:
            self.menu_requested.emit(gpos)

    def mouseMoveEvent(self, event) -> None:
        if self._press_pos is None:
            return super().mouseMoveEvent(event)
        gpos = event.globalPosition().toPoint()
        if not self._dragging and (gpos - self._press_pos).manhattanLength() >= DRAG_THRESHOLD:
            self._dragging = True
        if self._dragging:
            self.move(gpos - self._drag_offset)

    def mouseReleaseEvent(self, event) -> None:
        if self._press_pos is None:
            return super().mouseReleaseEvent(event)
        if self._dragging:
            self._save_position()
            self.resize(*WINDOW_SIZE)
            self.update()
            self._watch_focus = True
            self.raise_()
            self.activateWindow()
            if self.input_frame.isVisible() and self.input.isEnabled():
                self.input.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        else:
            self.toggle_input()
        self._press_pos = None
        self._dragging = False

    # ── 위치 저장 ─────────────────────────────────────────
    def _restore_position(self) -> None:
        prefs = UiPrefs.load(self.prefs_path)
        screens = [s.availableGeometry() for s in QGuiApplication.screens()]
        rects = [(g.x(), g.y(), g.width(), g.height()) for g in screens]
        if valid_position(prefs.x, prefs.y, WINDOW_SIZE, rects):
            self.move(prefs.x, prefs.y)
        else:
            g = QGuiApplication.primaryScreen().availableGeometry()
            self.move(*default_position(WINDOW_SIZE, (g.x(), g.y(), g.width(), g.height())))

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._screen_hooked and self.windowHandle() is not None:
            self.windowHandle().screenChanged.connect(self._on_screen_changed)
            QApplication.instance().focusChanged.connect(self._on_focus_changed)
            self.input.textEdited.connect(self._on_typed)
            self._screen_hooked = True
        if getattr(self, "_theme", None) and self._theme.float_idle:
            QTimer.singleShot(300, self._start_float)

    def _on_focus_changed(self, old, new) -> None:
        if self._watch_focus and (old is self.input or new is self.input):
            log.info("옮긴 뒤 입력창 포커스: %s → %s (창 활성: %s)", type(old).__name__ if old else "없음",
                     type(new).__name__ if new else "없음", self.isActiveWindow())

    def _on_typed(self, text: str) -> None:
        if self._watch_focus:
            self._watch_focus = False

    def _on_screen_changed(self, screen) -> None:
        self.resize(*WINDOW_SIZE)
        self.update()
        self.input_frame.update()
        if self.input_frame.isVisible() and self.input.isEnabled():
            self.input.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _save_position(self) -> None:
        UiPrefs(x=self.x(), y=self.y()).save(self.prefs_path)

    def build_menu(self, actions: list[tuple[str, callable]], parent: QMenu | None = None) -> QMenu:
        menu = parent if parent is not None else QMenu(self)
        for label, handler in actions:
            if label == "-":
                menu.addSeparator()
            elif isinstance(handler, list):
                self.build_menu(handler, menu.addMenu(label))
            else:
                action = menu.addAction(label)
                action.triggered.connect(handler)
        return menu