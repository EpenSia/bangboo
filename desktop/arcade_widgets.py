"""젠존제(ZZZ) 랜덤 플레이 · CRT 레트로 감성의 커스텀 QPainter 위젯 모음.

- ChamferedBubble      : 두툼한 라운드 말풍선 + 솔리드 잉크 그림자 + 은은한 CRT 주사선
- ArcadeButton         : 카세트 버튼 감성의 라운드 3D 버튼
- InterKnotCard        : 웜 다크 패널 + 라운드 인덱스 탭 카드
- ChamferedInputFrame  : 깔끔한 캡슐형 레트로 입력창
- BangbooHudDock       : 방부 발밑 소형 알약(Pill) 스티커 배지
"""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget,
)

LIME = "#D8FF00"
ORANGE = "#FF6B2B"
CYAN = "#5CE1E6"
PINK = "#FF5C77"
INK = "#1E1E22"
CREAM = "#FAF8F2"
PANEL = "#222227"
CARD = "#2B2B32"
GRAY = "#9A9AA4"
DISPLAY_FONT = "Bahnschrift"


def _draw_scanlines(painter: QPainter, clip_path: QPainterPath, rect: QRectF, alpha: int = 8) -> None:
    painter.save()
    painter.setClipPath(clip_path)
    painter.setPen(QPen(QColor(30, 30, 34, alpha), 1))
    y = int(rect.top()) + 2
    end_y = int(rect.bottom())
    while y < end_y:
        painter.drawLine(int(rect.left()), y, int(rect.right()), y)
        y += 3
    painter.restore()


# ── 1. 둥근 코믹/CRT 레트로 말풍선 ──────────────────────────
class ChamferedBubble(QWidget):
    """웜 크림색 둥근 말풍선 + 차콜 솔리드 그림자 + 은은한 브라운관 주사선."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._retro = True
        self._offset = 3
        self._tail_h = 8

        self.label = QLabel(self)
        self.label.setWordWrap(True)
        self.label.setTextFormat(Qt.TextFormat.RichText)
        self.label.setStyleSheet(f"background: transparent; color: {INK}; font-size: 13px; font-weight: 700;")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14 + self._offset, 10 + self._offset + self._tail_h)
        layout.addWidget(self.label)

    def set_retro(self, enabled: bool, shadow_color: str = LIME) -> None:
        self._retro = enabled
        lay = self.layout()
        if enabled:
            self.label.setStyleSheet(f"background: transparent; color: {INK}; font-size: 13px; font-weight: 700;")
            lay.setContentsMargins(14, 10, 14 + self._offset, 10 + self._offset + self._tail_h)
        else:
            self.label.setStyleSheet("background: transparent; color: #1d2b2a; font-size: 13px; font-weight: 400;")
            lay.setContentsMargins(12, 9, 12, 9)
        self.update()

    def setText(self, text: str) -> None:
        self.label.setText(text)
        self.adjustSize()
        self.update()

    def text(self) -> str:
        return self.label.text()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        if not self._retro:
            rect = QRectF(1.5, 1.5, self.width() - 3, self.height() - 3)
            p.setPen(QPen(QColor("#2F5E5A"), 2))
            p.setBrush(QColor("#FFFDF5"))
            p.drawRoundedRect(rect, 14, 14)
            return

        off = self._offset
        th = self._tail_h
        body = QRectF(2, 2, max(24.0, self.width() - off - 4), max(24.0, self.height() - off - th - 4))

        bubble_path = QPainterPath()
        bubble_path.addRoundedRect(body, 16, 16)

        # 부드러운 코믹 말풍선 꼬리 합치기
        cx = body.center().x()
        tail = QPainterPath()
        tail.moveTo(cx - 7, body.bottom() - 1)
        tail.quadTo(cx - 3, body.bottom() + th, cx, body.bottom() + th)
        tail.quadTo(cx + 3, body.bottom() + th, cx + 7, body.bottom() - 1)
        tail.closeSubpath()
        bubble_path = bubble_path.united(tail)

        # 1) 깔끔한 차콜 솔리드 그림자 (3px)
        p.save()
        p.translate(off, off)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(INK))
        p.drawPath(bubble_path)
        p.restore()

        # 2) 따뜻한 크림 화이트 본체 + 2.5px 잉크 외곽선
        p.setPen(QPen(QColor(INK), 2.5))
        p.setBrush(QColor(CREAM))
        p.drawPath(bubble_path)

        # 3) 아주 옅은 CRT 주사선 + 우측 상단 미니 테이프 점 2개
        _draw_scanlines(p, bubble_path, body, alpha=8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(LIME))
        p.drawEllipse(QRectF(body.right() - 22, body.top() + 7, 6, 6))
        p.setBrush(QColor(ORANGE))
        p.drawEllipse(QRectF(body.right() - 13, body.top() + 7, 6, 6))


# ── 2. 카세트 버튼 감성의 라운드 3D 버튼 ────────────────────
class ArcadeButton(QPushButton):
    """두툼한 라운드 사각형 + 클릭 시 쏙 들어가는 아날로그 스위치 버튼."""

    def __init__(self, text: str = "", accent: str = LIME, parent=None):
        super().__init__(text, parent)
        self.accent_color = QColor(accent)
        self._hovered = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(36)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pressed = self.isDown() or self.isChecked()
        depth = 3
        shift = 2 if pressed else 0
        body = QRectF(1.5, 1.5, max(16.0, self.width() - depth - 3), max(16.0, self.height() - depth - 3))

        # 하단 솔리드 그림자
        p.save()
        p.translate(depth, depth)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0F0F12"))
        p.drawRoundedRect(body, 11, 11)
        p.restore()

        # 버튼 상판
        p.save()
        p.translate(shift, shift)
        if not self.isEnabled():
            bg, fg = QColor("#1A1A1E"), QColor("#5A5A64")
        elif pressed:
            bg, fg = self.accent_color, QColor(INK)
        elif self._hovered:
            bg, fg = QColor("#34343D"), QColor(LIME)
        else:
            bg, fg = QColor(CARD), QColor(CREAM)

        p.setPen(QPen(QColor(LIME if self._hovered else "#0F0F12"), 2.2))
        p.setBrush(bg)
        p.drawRoundedRect(body, 11, 11)

        font = QFont(DISPLAY_FONT, 10, QFont.Weight.Bold)
        p.setFont(font)
        p.setPen(fg)
        p.drawText(body.adjusted(6, 0, -6, 0), Qt.AlignmentFlag.AlignCenter, self.text())
        p.restore()


# ── 3. 비디오 가게 인덱스 카드 컨테이너 ─────────────────────
class InterKnotCard(QWidget):
    """둥근 CRT 패널 + 상단 카세트 라벨 탭 카드."""

    def __init__(self, title: str = "", badge_color: str = LIME, parent=None):
        super().__init__(parent)
        self.title_text = title
        self.badge_color = QColor(badge_color)
        self.body_layout = QVBoxLayout(self)
        top_margin = 28 if title else 14
        self.body_layout.setContentsMargins(14, top_margin, 16, 16)
        self.body_layout.setSpacing(8)

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        top_offset = 10 if self.title_text else 2
        rect = QRectF(1.5, top_offset, self.width() - 6, self.height() - top_offset - 5)

        p.save()
        p.translate(3, 3)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0F0F12"))
        p.drawRoundedRect(rect, 14, 14)
        p.restore()

        p.setPen(QPen(QColor("#0F0F12"), 2.2))
        p.setBrush(QColor(PANEL))
        p.drawRoundedRect(rect, 14, 14)

        if self.title_text:
            font = QFont(DISPLAY_FONT, 9, QFont.Weight.Bold)
            p.setFont(font)
            tw = p.fontMetrics().horizontalAdvance(self.title_text) + 20
            tag_rect = QRectF(14, 2, tw, 20)
            p.setPen(QPen(QColor("#0F0F12"), 2))
            p.setBrush(self.badge_color)
            p.drawRoundedRect(tag_rect, 8, 8)
            p.setPen(QColor(INK))
            p.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, self.title_text)


# ── 4. 캡슐형 레트로 입력창 프레임 ──────────────────────────
class ChamferedInputFrame(QWidget):
    """과한 네온 테두리 없이 깔끔하게 떨어지는 캡슐형 입력창."""

    def __init__(self, line_edit: QLineEdit, parent=None):
        super().__init__(parent)
        self.edit = line_edit
        self._retro = True
        self.edit.setStyleSheet(
            f"QLineEdit {{ background: transparent; border: none; color: {CREAM}; "
            f"font-family: '{DISPLAY_FONT}', 'Malgun Gothic'; font-size: 13px; font-weight: 600; }}"
        )
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 4, 13, 6)
        row.setSpacing(5)
        self.prompt = QLabel("▶")
        self.prompt.setStyleSheet(f"color: {LIME}; font-weight: 800; font-size: 10px; background: transparent;")
        row.addWidget(self.prompt)
        row.addWidget(self.edit, 1)

    def set_retro(self, enabled: bool) -> None:
        self._retro = enabled
        self.prompt.setVisible(enabled)
        if enabled:
            self.edit.setStyleSheet(
                f"QLineEdit {{ background: transparent; border: none; color: {CREAM}; "
                f"font-family: '{DISPLAY_FONT}', 'Malgun Gothic'; font-size: 13px; font-weight: 600; }}"
            )
            self.layout().setContentsMargins(12, 4, 13, 6)
        else:
            self.edit.setStyleSheet(
                "QLineEdit { background: transparent; border: none; color: #1d2b2a; font-size: 13px; }"
            )
            self.layout().setContentsMargins(10, 4, 10, 4)
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self._retro:
            p.setPen(QPen(QColor("#2F5E5A"), 2))
            p.setBrush(QColor("#FFFFFF"))
            p.drawRoundedRect(QRectF(1.5, 1.5, self.width() - 3, self.height() - 3), 12, 12)
            return

        off = 3
        rect = QRectF(1.5, 1.5, self.width() - off - 3, self.height() - off - 3)

        # 단일 차콜 솔리드 그림자
        p.save()
        p.translate(off, off)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0F0F12"))
        p.drawRoundedRect(rect, 14, 14)
        p.restore()

        # 입력창 본체 (포커스될 때만 라임 테두리 포인트)
        border = QColor(LIME) if self.edit.hasFocus() else QColor(INK)
        p.setPen(QPen(border, 2.2))
        p.setBrush(QColor(PANEL))
        p.drawRoundedRect(rect, 14, 14)


# ── 5. 방부 발밑 소형 알약(Pill) 스티커 배지 ────────────────
class BangbooHudDock(QWidget):
    """과한 전술 게이지 대신 방부 발밑에 작게 붙는 귀여운 상태 스티커."""

    MOOD_META = {
        "neutral": ("IDLE", LIME),
        "happy": ("HAPPY", CYAN),
        "excited": ("EXCITED!", ORANGE),
        "sad": ("SULKY", GRAY),
        "angry": ("ANGRY!", PINK),
        "confused": ("HUH?", CYAN),
        "sleepy": ("SLEEPY", GRAY),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._emotion = "neutral"
        self.setFixedSize(94, 24)

    def set_emotion(self, emotion: str) -> None:
        self._emotion = emotion
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        label, hex_color = self.MOOD_META.get(self._emotion, self.MOOD_META["neutral"])
        dot_color = QColor(hex_color)

        rect = QRectF(1.5, 1.5, self.width() - 5, self.height() - 5)
        radius = rect.height() / 2.0

        # 2px 솔리드 그림자
        p.save()
        p.translate(2, 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#0F0F12"))
        p.drawRoundedRect(rect, radius, radius)
        p.restore()

        # 알약 본체
        p.setPen(QPen(QColor("#0F0F12"), 2))
        p.setBrush(QColor(INK))
        p.drawRoundedRect(rect, radius, radius)

        # 좌측 상태 점(LED)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(dot_color)
        p.drawEllipse(QRectF(rect.left() + 8, rect.center().y() - 3.5, 7, 7))

        # 상태 텍스트
        font = QFont(DISPLAY_FONT, 8, QFont.Weight.Bold)
        p.setFont(font)
        p.setPen(QColor(CREAM))
        p.drawText(rect.adjusted(18, 0, -6, 0), Qt.AlignmentFlag.AlignCenter, label)


# ── 단독 실행 시각 미리보기 데모 ──────────────────────────────
if __name__ == "__main__":
    import sys

    app = QApplication(sys.argv)
    demo = QWidget()
    demo.setWindowTitle("BANGBOO // ZZZ RETRO PREVIEW")
    demo.setStyleSheet(f"background-color: #18181C; color: {CREAM};")
    demo.resize(420, 440)

    root = QVBoxLayout(demo)
    root.setContentsMargins(18, 18, 18, 18)
    root.setSpacing(14)

    bubble = ChamferedBubble()
    bubble.setText(
        f"<span style='background:{INK}; color:{LIME}; font-style:italic; padding:1px 5px;'>▶ 웅나! 웅나나!</span><br>"
        "테스트 잘 받았어! 방부 지금 아주 쌩쌩하고 기분 좋아요."
    )
    root.addWidget(bubble)

    hud = BangbooHudDock()
    hud.set_emotion("excited")
    root.addWidget(hud, alignment=Qt.AlignmentFlag.AlignHCenter)

    card = InterKnotCard("RANDOM PLAY // TAPE-01", LIME)
    info = QLabel("둥근 CRT 베젤과 따뜻한 크림색 말풍선으로 정돈된 젠존제 레트로 톤입니다.")
    info.setWordWrap(True)
    info.setStyleSheet(f"color: {CREAM}; background: transparent;")
    card.body_layout.addWidget(info)

    btn_row = QHBoxLayout()
    for txt, col, emo in (("IDLE", LIME, "neutral"), ("HAPPY", CYAN, "happy"), ("EXCITED", ORANGE, "excited")):
        btn = ArcadeButton(txt, accent=col)
        btn.clicked.connect(lambda _=False, e=emo: hud.set_emotion(e))
        btn_row.addWidget(btn)
    card.body_layout.addLayout(btn_row)
    root.addWidget(card)

    edit = QLineEdit()
    edit.setPlaceholderText("명령 입력… (↑↓ 기록, Esc 닫기)")
    inp = ChamferedInputFrame(edit)
    edit.returnPressed.connect(lambda: (bubble.setText(f"<b>▶ 입력:</b> {edit.text()}"), edit.clear()))
    root.addWidget(inp)

    demo.show()
    sys.exit(app.exec())