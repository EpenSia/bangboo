"""화면 구석에 떠 있는 방부 캐릭터 창.

- 테두리 없는 투명 창, 항상 위, 작업 표시줄에 안 나옴
- 캐릭터를 끌어서 옮길 수 있음 (위치는 data/ui.json에 저장)
- 캐릭터를 클릭하면 입력창이 열리고 닫힘
- 우클릭하면 메뉴
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QMovie, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit, QMenu, QVBoxLayout, QWidget

from logic_core.logs import get_logger
from desktop.ui_logic import (
    InputHistory, UiPrefs, bubble_duration_ms, bubble_html, default_position, find_character_image, notice_html,
    valid_position,
)

log = get_logger(__name__)
WINDOW_SIZE = (280, 380)
CHARACTER_SIZE = 150
BUBBLE_AREA_HEIGHT = 180
INPUT_AREA_HEIGHT = 36
DRAG_THRESHOLD = 5   # 이만큼 이상 움직여야 '끌기', 아니면 '클릭'

BADGE_STYLE = ("QLabel { background: #2F5E5A; color: #FFFDF5; border-radius: 9px; padding: 2px 7px; "
               "font-size: 12px; font-weight: bold; }")
BUBBLE_STYLE = """
QLabel {
    background: #FFFDF5; border: 2px solid #2F5E5A; border-radius: 14px;
    padding: 8px 10px; color: #1d2b2a; font-size: 13px;
}"""
INPUT_STYLE = """
QLineEdit {
    background: #FFFFFF; border: 2px solid #2F5E5A; border-radius: 12px;
    padding: 4px 10px; font-size: 13px;
}"""


class HistoryLineEdit(QLineEdit):
    """↑/↓로 예전에 보낸 말을 다시 불러오는 입력창 (PowerShell처럼)."""

    def __init__(self, history: InputHistory):
        super().__init__()
        self.history = history

    def mousePressEvent(self, event) -> None:
        # 테두리 없는 도구 창은 옮긴 뒤 Windows가 키보드 입력을 다른 창에 둔 채로 남길 때가 있음
        # → 입력창을 누르면 확실히 이 창을 앞으로 가져오고 입력창에 커서를 둔다
        window = self.window()
        window.raise_()
        window.activateWindow()
        self.setFocus(Qt.FocusReason.MouseFocusReason)
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Up:
            self.setText(self.history.previous(self.text()))
            self.end(False)   # 커서를 맨 끝으로
            return
        if event.key() == Qt.Key.Key_Down:
            self.setText(self.history.next(self.text()))
            self.end(False)
            return
        super().keyPressEvent(event)


def load_pixmap(path: Path, size: int) -> QPixmap:
    """정지 그림 불러오기. GIF는 첫 장면만 (트레이 아이콘, 미리보기용)."""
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
    """GIF 애니메이션. 비율을 지키면서 size 안에 맞춘다."""
    movie = QMovie(str(path))
    movie.jumpToFrame(0)
    frame = movie.currentImage().size()
    if frame.width() > 0 and frame.height() > 0:
        movie.setScaledSize(frame.scaled(QSize(size, size), Qt.AspectRatioMode.KeepAspectRatio))
    movie.setCacheMode(QMovie.CacheMode.CacheAll)
    return movie


class CharacterWindow(QWidget):
    message_sent = Signal(str)       # 주인이 입력창에 쓴 말
    menu_requested = Signal(QPoint)  # 우클릭 위치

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

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # 크기를 '고정'(최소=최대)하지 않는다: 배율이 다른 모니터(예: 4K 200% ↔ FHD 100%)로 옮기면
        # Windows와 Qt가 크기를 두고 다투면서(setGeometry 경고) 투명 창이 다시 그려지지 않아
        # 입력창에 글자가 안 보이는 문제가 있었음. 크기는 정해 두되 모니터가 바뀌면 다시 맞춘다.
        self.resize(*WINDOW_SIZE)
        self._screen_hooked = False
        self._watch_focus = False      # 옮긴 직후 한동안 포커스 흐름을 로그에 남김 (진단용)

        # 말풍선 (위쪽 고정 영역, 아래 정렬)
        bubble_area = QWidget()
        bubble_area.setFixedHeight(BUBBLE_AREA_HEIGHT)
        bubble_layout = QVBoxLayout(bubble_area)
        bubble_layout.setContentsMargins(0, 0, 0, 0)
        bubble_layout.addStretch()
        self.bubble = QLabel()
        self.bubble.setWordWrap(True)
        self.bubble.setTextFormat(Qt.TextFormat.RichText)
        self.bubble.setStyleSheet(BUBBLE_STYLE)
        self.bubble.setMaximumWidth(WINDOW_SIZE[0])
        self.bubble.hide()
        bubble_layout.addWidget(self.bubble)

        # 캐릭터
        self.character = QLabel()
        self.character.setFixedSize(CHARACTER_SIZE, CHARACTER_SIZE)
        self.character.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.character.setCursor(Qt.CursorShape.PointingHandCursor)
        self.character.setToolTip("클릭: 말 걸기 / 끌기: 옮기기 / 우클릭: 메뉴")
        # 집중 모드 남은 시간 ('🍅 24:59') — 캐릭터 위에 겹쳐 그림 (배치에 영향 없음)
        self.badge = QLabel(self.character)
        self.badge.setStyleSheet(BADGE_STYLE)
        self.badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.badge.hide()

        # 입력창 (아래 고정 영역)
        input_area = QWidget()
        input_area.setFixedHeight(INPUT_AREA_HEIGHT)
        input_layout = QVBoxLayout(input_area)
        input_layout.setContentsMargins(0, 0, 0, 0)
        self.history = InputHistory()
        self.input = HistoryLineEdit(self.history)
        self.input.setPlaceholderText("말 걸기… (↑↓ 이전 입력, Esc 닫기)")
        self.input.setStyleSheet(INPUT_STYLE)
        self.input.returnPressed.connect(self._send)
        self.input.hide()
        input_layout.addWidget(self.input)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(4)
        layout.addWidget(bubble_area)
        layout.addWidget(self.character, alignment=Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(input_area)

        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self.bubble.hide)

        self.set_emotion("neutral")
        self._restore_position()

    # ── 표정 ──────────────────────────────────────────────
    def set_emotion(self, emotion: str) -> None:
        self._emotion = emotion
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
        """설정 창에서 그림을 바꾼 뒤 호출: 캐시를 비우고 지금 표정을 다시 그림."""
        self._pixmaps.clear()
        self.set_emotion(self._emotion)

    def _stop_movie(self) -> None:
        if self._movie is not None:
            self._movie.stop()
            self.character.clear()          # 라벨에서 애니메이션 떼어 내기
            self._movie.deleteLater()
            self._movie = None

    # ── 말풍선 ────────────────────────────────────────────
    def set_badge(self, text: str) -> None:
        """캐릭터 왼쪽 위의 작은 표시. 빈 글이면 숨김."""
        if not text:
            if self.badge.isVisible():
                self.badge.hide()
            return
        if self.badge.text() != text:
            self.badge.setText(text)
            self.badge.adjustSize()
        if not self.badge.isVisible():
            self.badge.move(0, 0)
            self.badge.show()
            self.badge.raise_()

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
        self.input.show()
        self.input.setFocus()
        # 창이 막 앞으로 오는 중이면 첫 setFocus가 무시될 수 있어서 한 번 더
        QTimer.singleShot(50, lambda: self.input.isVisible() and self.input.setFocus())

    def toggle_input(self) -> None:
        if self.input.isVisible():
            self.input.hide()
        else:
            self.open_input()

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        self.input.setEnabled(not busy)
        if not busy:
            self.input.setFocus()

    def _send(self) -> None:
        text = self.input.text().strip()
        if not text or self.busy:
            return
        self.history.add(text)
        self.input.clear()
        self.message_sent.emit(text)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.input.hide()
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
            self.resize(*WINDOW_SIZE)         # 끌다가 모니터 경계에서 크기가 틀어졌으면 되돌림
            self.update()
            self._watch_focus = True
            log.info("방부를 옮김 (창 활성: %s, 입력창 보임: %s, 켜짐: %s)",
                     self.isActiveWindow(), self.input.isVisible(), self.input.isEnabled())
            # 옮긴 뒤에도 바로 입력할 수 있게 (모니터를 넘어가면 Windows가 키보드 입력을 놓칠 때가 있음)
            self.raise_()
            self.activateWindow()
            if self.input.isVisible() and self.input.isEnabled():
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
            # 진단: 옮긴 뒤 입력이 안 될 때 키보드가 어디로 가는지 (입력 내용은 남기지 않음)
            QApplication.instance().focusChanged.connect(self._on_focus_changed)
            self.input.textEdited.connect(self._on_typed)
            self._screen_hooked = True

    def _on_focus_changed(self, old, new) -> None:
        if self._watch_focus and (old is self.input or new is self.input):
            log.info("옮긴 뒤 입력창 포커스: %s → %s (창 활성: %s)", type(old).__name__ if old else "없음",
                     type(new).__name__ if new else "없음", self.isActiveWindow())

    def _on_typed(self, text: str) -> None:
        if self._watch_focus:
            log.info("옮긴 뒤 입력창이 글자를 받음 (%d글자)", len(text))
            self._watch_focus = False

    def _on_screen_changed(self, screen) -> None:
        """다른 배율의 모니터로 넘어가면 크기를 다시 맞추고 전부 다시 그린다."""
        log.info("화면 이동: %s (배율 %.2f)", screen.name() if screen else "?", screen.devicePixelRatio() if screen else 0)
        self.resize(*WINDOW_SIZE)
        self.update()
        self.input.update()
        if self.input.isVisible() and self.input.isEnabled():
            self.input.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _save_position(self) -> None:
        UiPrefs(x=self.x(), y=self.y()).save(self.prefs_path)

    def build_menu(self, actions: list[tuple[str, callable]], parent: QMenu | None = None) -> QMenu:
        """actions: (이름, 실행할 것). 실행할 것 자리에 목록을 넣으면 하위 메뉴."""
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
