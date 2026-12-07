"""설정창 HUD 껍데기 (레트로 테마 전용 위젯).

구성: 위 전광판 · HUD 헤더(아바타·이름·사용량 칩·CRT 토글) · 왼쪽 내비 카드 · 가운데 하드 섀도 패널(기존 탭 내용)
· 오른쪽 방부 모니터 + 시스템 스캔 타일 · 아래 푸터. 클래식 테마에서는 전부 숨고 원래 탭 모양으로 돌아간다.
그리기는 QSS 대신 QPainter로 해서 앱 전체 QSS(QPushButton 등)와 섞이지 않게 했다.
"""

from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget, QFrame,
)

from desktop import theme

EDGE = "#0F0F12"          # 굵은 외곽선 색
ACCENT_COLORS = {"lime": theme.LIME, "orange": theme.ORANGE, "cyan": theme.CYAN, "pink": theme.PINK}
ALIGN_LEFT = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
ALIGN_CENTER = int(Qt.AlignmentFlag.AlignCenter)


def is_retro() -> bool:
    return theme.current().id == "retro"


def _font(size: int, weight=QFont.Weight.Bold, italic: bool = False, display: bool = False) -> QFont:
    f = QFont("Bahnschrift" if display else "Malgun Gothic", size, weight)
    f.setItalic(italic)
    return f


def _antialias(p: QPainter) -> None:
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)


# ── 하드 섀도 패널 ─────────────────────────────────────────
class HardPanel(QWidget):
    """두꺼운 검은 외곽선 + 번지지 않는 오프셋 그림자 카드. 클래식에서는 아무것도 안 그린다."""

    def __init__(self, shadow: str = "#000000", radius: int = 22, offset: int = 5, pad: int = 14,
                 fill: str = theme.PANEL, parent=None):
        super().__init__(parent)
        self.shadow, self.radius, self.offset, self.pad, self.fill = shadow, radius, offset, pad, fill
        self.body = QVBoxLayout(self)
        self.refresh()

    def refresh(self) -> None:
        if is_retro():
            self.body.setContentsMargins(self.pad, self.pad, self.pad + self.offset, self.pad + self.offset)
        else:
            self.body.setContentsMargins(0, 0, 0, 0)
        self.update()

    def paintEvent(self, event) -> None:
        if not is_retro():
            return
        p = QPainter(self)
        _antialias(p)
        o = self.offset
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5 - o, -1.5 - o)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self.shadow))
        p.drawRoundedRect(r.translated(o, o), self.radius, self.radius)
        p.setBrush(QColor(self.fill))
        p.setPen(QPen(QColor(EDGE), 3))
        p.drawRoundedRect(r, self.radius, self.radius)
        p.end()


# ── 왼쪽 내비게이션 카드 ──────────────────────────────────
class NavCard(QAbstractButton):
    """'GENERAL // 01' + '일반' 두 줄 카드. 선택되면 라임색으로 채워진다."""

    def __init__(self, code: str, title: str, accent: str, parent=None):
        super().__init__(parent)
        self.code, self.title, self.accent = code, title, ACCENT_COLORS.get(accent, theme.LIME)
        self.dot = False
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setToolTip(title)

    def sizeHint(self) -> QSize:
        return QSize(200, 62)

    def set_dot(self, on: bool) -> None:
        if on != self.dot:
            self.dot = on
            self.update()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        sel, down, hover = self.isChecked(), self.isDown(), self.underMouse()
        o = 1 if down else 4                       # 누르면 그림자가 줄며 눌리는 느낌
        shift = 3 if down else (-1 if hover and not sel else 0)
        r = QRectF(self.rect()).adjusted(2, 2, -6, -6).translated(shift, shift)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(r.translated(o, o), 16, 16)
        fill = theme.LIME if sel else (theme.CARD if hover else theme.PANEL)
        p.setBrush(QColor(fill))
        p.setPen(QPen(QColor(EDGE), 3))
        p.drawRoundedRect(r, 16, 16)

        text_r = r.adjusted(16, 8, -34, -8)
        p.setFont(_font(8, QFont.Weight.Bold, italic=True, display=True))
        code_color = QColor(theme.INK) if sel else QColor(self.accent)
        if sel:
            code_color.setAlpha(170)
        p.setPen(code_color)
        p.drawText(QRectF(text_r.left(), text_r.top(), text_r.width(), text_r.height() / 2), ALIGN_LEFT, self.code)
        p.setFont(_font(11, QFont.Weight.Black))
        p.setPen(QColor(theme.INK if sel else theme.CREAM))
        p.drawText(QRectF(text_r.left(), text_r.center().y() - 2, text_r.width(), text_r.height() / 2 + 2),
                   ALIGN_LEFT, self.title)

        # 오른쪽 표시: 선택 → 검은 알약 ▶ / 켜진 기능 → 색 점
        cx, cy = r.right() - 20, r.center().y()
        if sel:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.INK))
            p.drawRoundedRect(QRectF(cx - 11, cy - 10, 22, 20), 10, 10)
            p.setPen(QColor(theme.LIME))
            p.setFont(_font(8, QFont.Weight.Black, display=True))
            p.drawText(QRectF(cx - 11, cy - 10, 22, 20), ALIGN_CENTER, "▶")
        elif self.dot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(self.accent))
            p.drawEllipse(QRectF(cx - 5, cy - 5, 10, 10))
        p.end()


class NavRail(QScrollArea):
    """세로로 쌓인 NavCard 목록 (탭이 많아서 스크롤)."""
    selected = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NavScroll")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        inner = QWidget()
        inner.setObjectName("NavInner")
        inner.setAutoFillBackground(False)
        self._box = QVBoxLayout(inner)
        self._box.setContentsMargins(0, 2, 6, 2)
        self._box.setSpacing(4)
        self._box.addStretch(1)
        self.setWidget(inner)
        self.cards: list[NavCard] = []
        self.setFixedWidth(236)

    def add_card(self, card: NavCard) -> None:
        index = len(self.cards)
        self.cards.append(card)
        self._box.insertWidget(self._box.count() - 1, card)
        card.clicked.connect(lambda _=False, i=index: self._clicked(i))

    def _clicked(self, index: int) -> None:
        self.set_current(index)      # 이미 선택된 카드를 다시 눌러도 선택이 풀리지 않게
        self.selected.emit(index)

    def set_current(self, index: int) -> None:
        for i, c in enumerate(self.cards):
            c.setChecked(i == index)
        if 0 <= index < len(self.cards):
            self.ensureWidgetVisible(self.cards[index], 0, 8)


# ── 가운데 제목 ───────────────────────────────────────────
class SkewBar(QWidget):
    def __init__(self, color: str = theme.LIME, parent=None):
        super().__init__(parent)
        self.color = color
        self.setFixedSize(16, 30)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        poly = QPolygonF([QPointF(6, 1), QPointF(15, 1), QPointF(10, 29), QPointF(1, 29)])
        p.setBrush(QColor(self.color))
        p.setPen(QPen(QColor(EDGE), 2))
        p.drawPolygon(poly)
        p.end()


class SectionTitle(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(10)
        row.addWidget(SkewBar())
        self.title = QLabel()
        self.title.setStyleSheet(f"color:{theme.CREAM}; font-size:20px; font-weight:900;")
        self.eng = QLabel()
        self.eng.setStyleSheet(f"color:{theme.LIME}; font-family:{theme.DISPLAY_FONT}; font-size:15px; "
                               "font-weight:800; font-style:italic;")
        self.tip = QLabel()
        self.tip.setStyleSheet(f"color:{theme.GRAY}; font-size:12px;")
        row.addWidget(self.title)
        row.addWidget(self.eng)
        row.addSpacing(8)
        row.addWidget(self.tip, 1)

    def set(self, title: str, eng: str, tip: str) -> None:
        self.title.setText(title)
        self.eng.setText(eng)
        self.tip.setText(tip)


# ── HUD 헤더 ──────────────────────────────────────────────
class Avatar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.pixmap: QPixmap | None = None
        self.setFixedSize(64, 62)

    def set_pixmap(self, pm: QPixmap | None) -> None:
        self.pixmap = pm
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        box = QRectF(2, 2, 50, 50)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(box.translated(3, 3), 12, 12)
        p.setBrush(QColor(theme.LIME))
        p.setPen(QPen(QColor(EDGE), 3))
        p.drawRoundedRect(box, 12, 12)
        if self.pixmap is not None and not self.pixmap.isNull():
            pm = self.pixmap
            p.drawPixmap(int(box.center().x() - pm.width() / 2), int(box.center().y() - pm.height() / 2), pm)
        badge = QRectF(32, 40, 30, 16)          # 오른쪽 아래 'AI' 배지
        p.setBrush(QColor(theme.ORANGE))
        p.setPen(QPen(QColor(EDGE), 2))
        p.drawRoundedRect(badge, 4, 4)
        p.setPen(QColor(theme.INK))
        p.setFont(_font(7, QFont.Weight.Black, display=True))
        p.drawText(badge, ALIGN_CENTER, "AI")
        p.end()


class Chip(QAbstractButton):
    """검은 알약 칩: 왼쪽 동그란 아이콘 + 글자. 누를 수 있게 만들면 토글 버튼으로도 쓴다."""

    def __init__(self, icon: str, icon_color: str, text: str = "", text_color: str = theme.CREAM, parent=None):
        super().__init__(parent)
        self.icon, self.icon_color, self.label, self.text_color = icon, icon_color, text, text_color
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_text(self, text: str, color: str | None = None) -> None:
        self.label = text
        if color:
            self.text_color = color
        self.updateGeometry()
        self.update()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def sizeHint(self) -> QSize:
        w = QFontMetrics(_font(10, QFont.Weight.Bold, display=True)).horizontalAdvance(self.label)
        return QSize(w + 52, 36)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        p.setBrush(QColor(0, 0, 0, 215))
        p.setPen(QPen(QColor("#3F3F46" if not self.underMouse() or not self.isCheckable() else theme.LIME), 2))
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        ic = QRectF(r.left() + 7, r.center().y() - 9, 18, 18)
        p.setBrush(QColor(self.icon_color))
        p.setPen(QPen(QColor(EDGE), 1))
        p.drawEllipse(ic)
        p.setPen(QColor(theme.INK))
        p.setFont(_font(8, QFont.Weight.Black, display=True))
        p.drawText(ic, ALIGN_CENTER, self.icon)
        p.setPen(QColor(self.text_color))
        p.setFont(_font(10, QFont.Weight.Bold, display=True))
        p.drawText(QRectF(ic.right() + 8, r.top(), r.width(), r.height()), ALIGN_LEFT, self.label)
        p.end()


class HeaderBase(QWidget):
    """HUD 헤더 공통: 왼쪽 아바타·이름·배지·상태 줄, 오른쪽 칩들(add_chip)."""

    def __init__(self, badge: str, parent=None):
        super().__init__(parent)
        self.setFixedHeight(78)
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(16, 6, 16, 10)
        self._row.setSpacing(12)
        self.avatar = Avatar()
        self._row.addWidget(self.avatar)

        names = QVBoxLayout()
        names.setSpacing(2)
        top = QHBoxLayout()
        top.setSpacing(8)
        self.name = QLabel()
        self.name.setStyleSheet(f"color:{theme.CREAM}; font-family:{theme.DISPLAY_FONT}; font-size:21px; "
                                "font-weight:900; font-style:italic;")
        self.badge = QLabel(badge)
        self.badge.setStyleSheet(f"background:{theme.LIME}; color:{theme.INK}; border:2px solid {EDGE}; "
                                 f"border-radius:6px; padding:0 6px; font-family:{theme.DISPLAY_FONT}; "
                                 "font-size:11px; font-weight:800;")
        top.addWidget(self.name)
        top.addWidget(self.badge)
        top.addStretch(1)
        self.status = QLabel()
        self.status.setStyleSheet(f"color:{theme.GRAY}; font-size:11px; font-weight:700;")
        names.addStretch(1)
        names.addLayout(top)
        names.addWidget(self.status)
        names.addStretch(1)
        self._row.addLayout(names, 1)

    def add_chip(self, chip: "Chip") -> "Chip":
        self._row.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
        return chip

    def set_name(self, name: str) -> None:
        self.name.setText(name.upper() if name.isascii() else name)

    def set_status(self, text: str, ok: bool = True) -> None:
        self.status.setText(f"<span style='color:{theme.LIME if ok else theme.PINK}'>●</span> {text}")

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.PANEL))
        p.fillRect(QRect(0, self.height() - 4, self.width(), 4), QColor("#000000"))
        p.end()


class HudHeader(HeaderBase):
    crt_toggled = Signal(bool)

    def __init__(self, version: str, parent=None):
        super().__init__(f"v{version}", parent)
        self.cost = self.add_chip(Chip("$", "#FBBF24"))
        self.calls = self.add_chip(Chip("⚡", theme.LIME, text_color=theme.LIME))
        self.crt = self.add_chip(Chip("●", theme.LIME, "CRT: ON"))
        self.crt.setCheckable(True)
        self.crt.setChecked(True)
        self.crt.setCursor(Qt.CursorShape.PointingHandCursor)
        self.crt.setToolTip("브라운관 주사선 효과 켜기/끄기")
        self.crt.toggled.connect(self._on_crt)

    def _on_crt(self, on: bool) -> None:
        self.crt.icon_color = theme.LIME if on else "#6B6B75"
        self.crt.set_text("CRT: ON" if on else "CRT: OFF")
        self.crt_toggled.emit(on)

    def set_info(self, name: str, has_key: bool, calls: int, cost: float | None) -> None:
        self.set_name(name)
        if has_key:
            self.set_status("API LINK // 두뇌 연결 양호", True)
        else:
            self.set_status("NO KEY // API 키를 등록해 주세요", False)
        self.cost.set_text(f"{cost:,.2f}" if cost is not None else "-")
        self.calls.set_text(f"{calls:,} CALLS")
        self.cost.setToolTip("이번 달 예상 비용 (USD)")
        self.calls.setToolTip("이번 달 API 호출 수")


# ── 오른쪽: 방부 모니터 ────────────────────────────────────
class MonitorScreen(QWidget):
    """어두운 망점 화면 안에서 방부가 둥실둥실 떠 있는 모니터."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pixmap: QPixmap | None = None
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self.setMinimumHeight(96)

    def set_pixmap(self, pm: QPixmap | None) -> None:
        self.pixmap = pm
        self.update()

    def showEvent(self, event) -> None:
        self._timer.start(40)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._phase = (self._phase + 0.08) % (2 * math.pi)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        p.setBrush(QColor("#101014"))
        p.setPen(QPen(QColor(EDGE), 3))
        p.drawRoundedRect(r, 16, 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 22))               # 망점
        y = int(r.top()) + 8
        while y < r.bottom() - 6:
            x = int(r.left()) + 8 + (6 if (y // 12) % 2 else 0)
            while x < r.right() - 6:
                p.drawEllipse(QRectF(x, y, 2.6, 2.6))
                x += 12
            y += 12
        if self.pixmap is not None and not self.pixmap.isNull():
            pm = self.pixmap
            dy = math.sin(self._phase) * 5
            p.drawPixmap(int(r.center().x() - pm.width() / 2), int(r.center().y() - pm.height() / 2 + dy), pm)
        p.setPen(QColor(0, 0, 0, 60))                       # 주사선
        for yy in range(int(r.top()) + 3, int(r.bottom()) - 2, 3):
            p.drawLine(int(r.left()) + 3, yy, int(r.right()) - 3, yy)
        p.end()


class SpeechCard(QWidget):
    """흰 말풍선 + 라임 하드 섀도."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.setMinimumHeight(54)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_text(self, text: str) -> None:
        self.text = text
        self.updateGeometry()
        self.update()

    def heightForWidth(self, w: int) -> int:
        fm = QFontMetrics(_font(9, QFont.Weight.Bold))
        br = fm.boundingRect(QRect(0, 0, max(40, w - 34), 2000), int(Qt.TextFlag.TextWordWrap), self.text)
        return max(54, br.height() + 26)

    def hasHeightForWidth(self) -> bool:
        return True

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -4.5, -4.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.LIME))
        p.drawRoundedRect(r.translated(3, 3), 12, 12)
        p.setBrush(QColor("#FFFFFF"))
        p.setPen(QPen(QColor("#000000"), 2))
        p.drawRoundedRect(r, 12, 12)
        p.setPen(QColor("#000000"))
        p.setFont(_font(9, QFont.Weight.Bold))
        p.drawText(r.adjusted(12, 8, -12, -8), int(Qt.AlignmentFlag.AlignCenter) | int(Qt.TextFlag.TextWordWrap), self.text)
        p.end()


class ColorButton(QAbstractButton):
    """색이 꽉 찬 작은 버튼 (대기/기쁨/경계)."""

    def __init__(self, text: str, color: str, text_color: str = theme.INK, parent=None):
        super().__init__(parent)
        self.label, self.color, self.text_color = text, color, text_color
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(38)

    def sizeHint(self) -> QSize:
        return QSize(70, 38)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        down = self.isDown()
        o, s = (1, 2) if down else (3, 0)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -4.5, -4.5).translated(s, s)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#000000"))
        p.drawRoundedRect(r.translated(o, o), 11, 11)
        p.setBrush(QColor(self.color).lighter(112) if self.underMouse() else QColor(self.color))
        p.setPen(QPen(QColor("#000000"), 2.5))
        p.drawRoundedRect(r, 11, 11)
        p.setPen(QColor(self.text_color))
        p.setFont(_font(9, QFont.Weight.Black))
        p.drawText(r, ALIGN_CENTER, self.label)
        p.end()

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)


def _badge_qss(bg: str, fg: str = theme.INK) -> str:
    return (f"background:{bg}; color:{fg}; border:2px solid {EDGE}; border-radius:5px; padding:1px 7px; "
            f"font-family:{theme.DISPLAY_FONT}; font-size:11px; font-weight:900;")


MOODS = {
    "idle": ("neutral", "NORMAL", theme.LIME),   # (감정, 배지 글, 색)
    "happy": ("happy", "HAPPY ★", theme.CYAN),
    "alert": ("angry", "ALERT!", theme.ORANGE),
}


class MonitorCard(HardPanel):
    mood_changed = Signal(str)   # "idle" | "happy" | "alert"

    def __init__(self, parent=None, buttons: bool = True):
        super().__init__(shadow="#000000", radius=24, pad=16, parent=parent)
        self.body.setSpacing(10)
        top = QHBoxLayout()
        self.tag = QLabel()
        self.tag.setStyleSheet(f"background:#000000; color:{theme.LIME}; border:1px solid #3F3F46; border-radius:7px; "
                               f"padding:3px 9px; font-family:{theme.DISPLAY_FONT}; font-size:11px; font-weight:800;")
        self.mood = QLabel()
        top.addWidget(self.tag)
        top.addStretch(1)
        top.addWidget(self.mood)
        self.body.addLayout(top)

        screen_box = QVBoxLayout()
        self.screen = MonitorScreen()
        self.speech = SpeechCard()
        screen_box.addWidget(self.screen, 1)
        screen_box.addWidget(self.speech)
        self.body.addLayout(screen_box, 1)

        if buttons:
            row = QHBoxLayout()
            row.setSpacing(8)
            for key, label in (("idle", "대기"), ("happy", "기쁨"), ("alert", "경계")):
                b = ColorButton(label, MOODS[key][2])
                b.clicked.connect(lambda _=False, k=key: self.mood_changed.emit(k))
                row.addWidget(b)
            self.body.addLayout(row)

    def set_name(self, name: str) -> None:
        self.tag.setText(f"BANGBOO // {name.upper() if name.isascii() else name}")

    def set_mood(self, key: str, pixmap: QPixmap | None, speech: str) -> None:
        _, badge, color = MOODS.get(key, MOODS["idle"])
        self.show_state(badge, color, pixmap, speech)

    def show_state(self, badge: str, color: str, pixmap: QPixmap | None, speech: str) -> None:
        self.mood.setText(badge)
        self.mood.setStyleSheet(_badge_qss(color))
        self.screen.set_pixmap(pixmap)
        self.speech.set_text(speech)


# ── 오른쪽: 시스템 스캔 타일 ───────────────────────────────
class TileButton(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.code, self.detail, self.on = "", "", False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(64)

    def set_tile(self, code: str, detail: str, on: bool, tip: str) -> None:
        self.code, self.detail, self.on = code, detail, on
        self.setToolTip(tip)
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(76, 64)

    def enterEvent(self, event) -> None:
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        _antialias(p)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self.on:
            p.setBrush(QColor(theme.LIME))
            p.setPen(QPen(QColor("#000000"), 2))
        else:
            p.setBrush(QColor("#3A3A44" if self.underMouse() else theme.CARD))
            p.setPen(QPen(QColor("#3F3F46"), 2))
        p.drawRoundedRect(r, 12, 12)
        p.setFont(_font(10, QFont.Weight.Black, display=True))
        p.setPen(QColor(theme.INK if self.on else (theme.CREAM if self.underMouse() else "#A1A1AA")))
        p.drawText(QRectF(r.left(), r.top() + 8, r.width(), r.height() / 2), ALIGN_CENTER, self.code)
        p.setFont(_font(7, QFont.Weight.Bold, display=True))
        p.setPen(QColor(theme.INK if self.on else theme.CYAN))
        p.drawText(QRectF(r.left(), r.center().y(), r.width(), r.height() / 2 - 6), ALIGN_CENTER, self.detail)
        p.end()


class StatusCard(HardPanel):
    open_tab = Signal(str)
    rescan = Signal()

    def __init__(self, parent=None, title: str = "시스템 스캔", subtitle: str = "타일을 누르면 그 설정으로 이동해요",
                 rescan_text: str = "↻ 다시 스캔 (RESCAN)"):
        super().__init__(shadow="#000000", radius=24, pad=16, parent=parent)
        self.body.setSpacing(10)
        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        t = QLabel(title)
        t.setStyleSheet(f"color:{theme.CREAM}; font-size:15px; font-weight:900;")
        s = QLabel(subtitle)
        s.setStyleSheet(f"color:{theme.GRAY}; font-size:11px;")
        titles.addWidget(t)
        titles.addWidget(s)
        self.score = QLabel()
        self.score.setStyleSheet(f"background:#000000; color:{theme.LIME}; border:1px solid {theme.LIME}; "
                                 f"border-radius:7px; padding:3px 9px; font-family:{theme.DISPLAY_FONT}; "
                                 "font-size:11px; font-weight:900;")
        top.addLayout(titles, 1)
        top.addWidget(self.score, 0, Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(top)

        self._grid_box = QWidget()
        self._grid_box.setObjectName("ScanGrid")
        self._grid_box.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._grid_box.setStyleSheet(f"#ScanGrid {{ background:#000000; border:2px solid #27272A; border-radius:16px; }}")
        grid = QGridLayout(self._grid_box)
        grid.setContentsMargins(10, 10, 10, 10)
        grid.setSpacing(8)
        self.tiles: list[TileButton] = []
        self._tabs: list[str] = []
        for i in range(6):
            tile = TileButton()
            tile.clicked.connect(lambda _=False, n=i: self._clicked(n))
            grid.addWidget(tile, i // 3, i % 3)
            self.tiles.append(tile)
        self.body.addWidget(self._grid_box)

        self.again = None
        if rescan_text:
            self.again = ColorButton(rescan_text, theme.CARD, theme.CREAM)
            self.again.clicked.connect(self.rescan)
            self.body.addWidget(self.again)

    def _clicked(self, n: int) -> None:
        if n < len(self._tabs):
            self.open_tab.emit(self._tabs[n])

    def set_tiles(self, tiles, score: str) -> None:
        self._tabs = [t.tab for t in tiles]
        for i, w in enumerate(self.tiles):
            if i < len(tiles):
                t = tiles[i]
                w.set_tile(t.code, t.detail, t.on, f"{t.tab} 열기" if t.tab else "")
                w.show()
            else:
                w.hide()
        self.score.setText(score)


# ── CRT 주사선 오버레이 ────────────────────────────────────
class CrtOverlay(QWidget):
    """창 전체 위에 얇은 가로줄을 덮는다. 마우스는 그대로 아래로 통과."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setPen(QColor(0, 0, 0, 34))
        r = event.rect()
        start = r.top() - (r.top() % 3) + 2
        for y in range(start, r.bottom() + 1, 3):
            p.drawLine(r.left(), y, r.right(), y)
        p.end()


class FooterLabel(QLabel):
    def __init__(self, version: str, parent=None, title: str = "BUTLER SETTINGS TERMINAL",
                 tail: str = "BANGBOO CONTROL"):
        super().__init__(parent)
        self.setText(f"{title} // <span style='color:{theme.LIME}'>{tail} v{version}</span>")
        self.setStyleSheet(f"color:{theme.GRAY}; font-family:{theme.DISPLAY_FONT}; font-size:11px; font-weight:700;")
