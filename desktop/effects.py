"""캐릭터 화면 효과: 간식·놀이 때 통통 튀기, 하트·부스러기·반짝이가 떠오르다 사라지기.

그림을 새로 그리지 않고 코드로만 움직여서, 기본 캐릭터든 직접 넣은 외형(GIF)이든 똑같이 동작한다.
"""

from __future__ import annotations

import random

from PySide6.QtCore import QAbstractAnimation, QEasingCurve, QParallelAnimationGroup, QPoint, QPropertyAnimation, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QGraphicsOpacityEffect, QLabel, QWidget

FX_SYMBOLS = {
    "crumbs": ["✨", "·", "✦"],
    "hearts": ["💕", "❤", "💗"],
    "sparkles": ["✨", "⭐", "✦"],
    "bolt": ["⚡", "✨", "⚡"],
}


def bounce(widget: QWidget, height: int = 14, duration: int = 600) -> None:
    """위로 두 번 통통. 끝나면 제자리 (레이아웃 안의 위젯도 됨)."""
    if getattr(widget, "_bouncing", False):
        return
    floating = getattr(widget, "_float", None)       # 둥실둥실 중이면 잠깐 멈추고 제자리에서
    if floating is not None:
        floating.pause()
        widget.move(getattr(widget, "_float_base", widget.pos()))
    start = widget.pos()
    anim = QPropertyAnimation(widget, b"pos", widget)
    anim.setDuration(duration)
    anim.setKeyValueAt(0.0, start)
    anim.setKeyValueAt(0.3, start - QPoint(0, height))
    anim.setKeyValueAt(0.6, start)
    anim.setKeyValueAt(0.8, start - QPoint(0, height // 2))
    anim.setKeyValueAt(1.0, start)
    anim.setEasingCurve(QEasingCurve.Type.OutQuad)
    widget._bouncing = True

    def done():
        widget.move(start)
        widget._bouncing = False
        if floating is not None:
            floating.resume()
    anim.finished.connect(done)
    anim.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


def burst(parent: QWidget, center: QPoint, symbols: list[str], count: int = 7, duration: int = 1300,
          size: int = 18) -> None:
    """center 근처에서 기호들이 위로 떠오르며 흐려짐. 끝나면 스스로 지워짐."""
    if not symbols:
        return
    group = QParallelAnimationGroup(parent)
    for i in range(count):
        label = QLabel(symbols[i % len(symbols)] if i < len(symbols) else random.choice(symbols), parent)
        font = QFont(label.font())
        font.setPointSize(size if i % 3 else size + 4)
        label.setFont(font)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        label.setStyleSheet("background: transparent;")
        label.adjustSize()
        x0 = center.x() + random.randint(-45, 45) - label.width() // 2
        y0 = center.y() + random.randint(-10, 25)
        label.move(x0, y0)
        label.show()
        label.raise_()

        move = QPropertyAnimation(label, b"pos")
        move.setDuration(duration + random.randint(-200, 200))
        move.setStartValue(QPoint(x0, y0))
        move.setEndValue(QPoint(x0 + random.randint(-30, 30), y0 - random.randint(60, 100)))
        move.setEasingCurve(QEasingCurve.Type.OutCubic)

        opacity = QGraphicsOpacityEffect(label)
        label.setGraphicsEffect(opacity)
        fade = QPropertyAnimation(opacity, b"opacity")
        fade.setDuration(move.duration())
        fade.setKeyValueAt(0.0, 1.0)
        fade.setKeyValueAt(0.6, 0.9)
        fade.setKeyValueAt(1.0, 0.0)

        group.addAnimation(move)
        group.addAnimation(fade)
        group.finished.connect(label.deleteLater)
    group.start(QAbstractAnimation.DeletionPolicy.DeleteWhenStopped)


def play_fx(window: QWidget, character: QWidget, kind: str, lead: str = "") -> None:
    """간식·놀이 결과 효과: 통통 + 기호 떠오르기. lead = 앞에 섞을 기호(간식 그림 등)."""
    symbols = FX_SYMBOLS.get(kind)
    bounce(character)
    if not symbols:
        return
    if lead:
        symbols = [lead] + symbols
    center = character.mapTo(window, QPoint(character.width() // 2, character.height() // 3))
    burst(window, center, symbols)
