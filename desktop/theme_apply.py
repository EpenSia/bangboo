"""테마를 실제 Qt 화면에 적용 (desktop/theme.py의 색·스타일시트를 씀)."""

from __future__ import annotations

import weakref
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QPainter, QPalette, QPen, QPolygon
from PySide6.QtWidgets import QApplication, QFrame, QStyleFactory

from desktop import theme
from logic_core.logs import get_logger
from logic_core.paths import resource

log = get_logger("theme")
_original_style: str | None = None
_original_palette: QPalette | None = None   # 테마를 바꾸기 전 Windows 기본 팔레트 (클래식 복원용)
_fonts_loaded = False
_assets_verified = False


def _save_if_changed(img: QImage, path: Path) -> None:
    """파일이 없거나 내용이 다를 때만 저장한다 (매 실행마다 덮어쓰지 않게)."""
    if path.exists():
        old = QImage(str(path)).convertToFormat(QImage.Format.Format_ARGB32)
        if not old.isNull() and old == img:
            return
    img.save(str(path))


def _ensure_crisp_textures() -> None:
    """새까맣거나 흐릿한 테마 텍스처를 픽셀 단위의 선명한 패턴 PNG로 보장한다."""
    global _assets_verified
    if _assets_verified:
        return
    _assets_verified = True
    try:
        folder = resource("assets", "theme")
        folder.mkdir(parents=True, exist_ok=True)

        # 1) scanlines.png: 흰 말풍선 위에서도 글씨가 선명하도록 알파 16(약 6%) 옅은 CRT 주사선
        scan_path = folder / "scanlines.png"
        need_scan = not scan_path.exists()
        if not need_scan:
            check = QImage(str(scan_path))
            if not check.isNull() and check.pixelColor(0, 0).alpha() > 60:
                need_scan = True
        if need_scan:
            img = QImage(2, 4, QImage.Format.Format_ARGB32)
            img.fill(QColor(0, 0, 0, 0))
            for y in (2, 3):
                for x in range(2):
                    img.setPixelColor(x, y, QColor(0, 0, 0, 16))
            img.save(str(scan_path))

        # 2) halftone.png: 어두운 배경(#0D0D0F) 위에서 은은하게 보이는 코믹 망점 패턴
        half_path = folder / "halftone.png"
        img = QImage(10, 10, QImage.Format.Format_ARGB32)
        img.fill(QColor(0, 0, 0, 0))
        dot = QColor("#1D1D24")
        for dx, dy in ((1, 1), (2, 1), (1, 2), (2, 2), (6, 6), (7, 6), (6, 7), (7, 7)):
            img.setPixelColor(dx, dy, dot)
        _save_if_changed(img, half_path)

        # 3) hazard.png: 45도 대각선 경고 사선 타일
        haz_path = folder / "hazard.png"
        img = QImage(20, 12, QImage.Format.Format_ARGB32)
        for y in range(12):
            for x in range(20):
                is_black = ((x + y) % 20) < 10
                img.setPixelColor(x, y, QColor("#0D0D0F" if is_black else "#D8FF00"))
        _save_if_changed(img, haz_path)
    except Exception:
        log.debug("텍스처 자동 생성 건너뜀", exc_info=True)


def _texture(name: str) -> str:
    _ensure_crisp_textures()
    path = resource("assets", "theme", name)
    return path.as_posix() if path.exists() else ""


def scanlines_path() -> str:
    return _texture("scanlines.png")


def load_fonts() -> list[str]:
    global _fonts_loaded
    if _fonts_loaded:
        return []
    _fonts_loaded = True
    families = []
    folder = resource("assets", "fonts")
    if folder.is_dir():
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() in (".ttf", ".otf"):
                fid = QFontDatabase.addApplicationFont(str(f))
                if fid >= 0:
                    families += QFontDatabase.applicationFontFamilies(fid)
    if families:
        log.info("글꼴 등록: %s", ", ".join(families))
    return families


_tickers: "weakref.WeakSet[HazardTicker]" = weakref.WeakSet()   # 살아 있는 전광판들 (테마 바뀌면 갱신)


class HazardTicker(QFrame):
    """레트로 터미널 스타일의 애니메이션 경고 전광판 스트립.

    set_messages([(글, 색이름), ...])로 색 있는 문구를 흘리고, label이 있으면 왼쪽에 고정 라벨을 붙인다."""

    MARQUEE = "  //  BUTLER OS  //  TERMINAL ONLINE  //  DATA LINK ACTIVE  "
    COLORS = {"lime": theme.LIME, "orange": theme.ORANGE, "cyan": theme.CYAN, "pink": theme.PINK,
              "cream": theme.CREAM}
    GAP = 44

    def __init__(self, parent=None, label: str = "", height: int = 22):
        super().__init__(parent)
        self.setObjectName("HazardStrip")
        self.setFixedHeight(height)
        self._offset = 0
        self._label = label
        self._messages: list[tuple[str, str]] = []
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        _tickers.add(self)   # 테마가 바뀌면 apply_theme()이 refresh()를 불러 준다
        self.refresh()

    def refresh(self) -> None:
        """현재 테마에 맞춰 보이기/숨기기 (설정창처럼 재사용되는 창도 테마 변경을 따라가게)."""
        want = theme.current().id == "retro"
        if want == self.isHidden():   # 실제로 바뀔 때만 → 불필요한 레이아웃 재계산 방지
            self.setVisible(want)

    def set_messages(self, messages: list[tuple[str, str]]) -> None:
        self._messages = list(messages)
        self.update()

    def showEvent(self, event) -> None:
        if theme.current().id == "retro":
            self._timer.start(50)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._offset = (self._offset + 1) % 1_000_000
        self.update()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        w, h = self.width(), self.height()

        # 배경: 라임 옐로우 + 45도 검은 경고 사선
        p.fillRect(0, 0, w, h, QColor(theme.LIME))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.INK))
        stripe_w = 12
        step = stripe_w * 2
        shift = self._offset % step
        for x in range(-step * 2 + shift, w + step * 2, step):
            p.drawPolygon(QPolygon([QPoint(x, 0), QPoint(x + stripe_w, 0),
                                    QPoint(x + stripe_w - h, h), QPoint(x - h, h)]))

        margin_x = 36
        if w <= margin_x * 2 + 40:
            p.end()
            return
        box = self.rect().adjusted(margin_x, 2, -margin_x, -2)
        p.fillRect(box, QColor(theme.INK))
        p.setPen(QPen(QColor(theme.LIME), 1))
        p.drawRect(box.adjusted(0, 0, -1, -1))

        font = QFont("Bahnschrift", 9, QFont.Weight.Black)
        font.setItalic(True)
        p.setFont(font)
        fm = p.fontMetrics()
        flags = int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)

        # 왼쪽 고정 라벨 (예: LIVE // SETTINGS)
        if self._label:
            lw = fm.horizontalAdvance(self._label) + 18
            p.setPen(QColor(theme.LIME))
            p.drawText(QRect(box.left() + 9, box.top(), lw, box.height()), flags, self._label)
            p.drawLine(box.left() + lw, box.top(), box.left() + lw, box.bottom())
            box = box.adjusted(lw + 1, 0, 0, 0)

        # 흐르는 문구 (색 있는 조각들을 이어 붙여 무한 반복)
        segs = [(t, self.COLORS.get(c, theme.LIME)) for t, c in self._messages] or [(self.MARQUEE, theme.LIME)]
        widths = [fm.horizontalAdvance(t) + self.GAP for t, _ in segs]
        total = max(1, sum(widths))
        p.setClipRect(box.adjusted(4, 0, -4, 0))
        x = box.left() + 6 - (self._offset * 2) % total
        while x < box.right():
            for (text, color), sw in zip(segs, widths):
                if x + sw > box.left():
                    p.setPen(QColor(color))
                    p.drawText(QRect(x, box.top(), sw, box.height()), flags, text)
                x += sw
                if x >= box.right():
                    break
        p.end()


def hazard_strip(parent=None, label: str = "", height: int = 22) -> HazardTicker:
    """창 맨 위 경고 사선 전광판 (레트로 테마에서만 보임)."""
    return HazardTicker(parent, label, height)


def apply_theme(app: QApplication, window, name: str) -> theme.Theme:
    global _original_style, _original_palette
    t = theme.set_current(name)
    if _original_style is None:
        _original_style = app.style().name()
        _original_palette = QPalette(app.palette())   # 맨 처음(아무 테마도 적용 전) 시스템 팔레트를 기억
    try:
        if t.id == "retro":
            app.setStyle(QStyleFactory.create("Fusion"))
            pal = QPalette()
            for role, color in theme.palette_colors(t).items():
                pal.setColor(getattr(QPalette.ColorRole, role), QColor(color))
            app.setPalette(pal)
        else:
            app.setStyle(QStyleFactory.create(_original_style) or QStyleFactory.create("Fusion"))
            # standardPalette()는 Windows 스타일의 옛 회색(#D4D0C8) 팔레트라 탁해 보인다 → 처음 팔레트로 복원
            app.setPalette(_original_palette if _original_palette is not None else QPalette())
        load_fonts()
        app.setStyleSheet(theme.app_qss(t, _texture("halftone.png"), _texture("hazard.png")))
        window.apply_theme(t, scanlines_path())
        for ticker in list(_tickers):   # 이미 만들어진 창(설정창 등)의 전광판도 바로 반영
            try:
                ticker.refresh()
            except RuntimeError:          # C++ 객체가 이미 지워진 경우
                pass
    except Exception:
        log.exception("테마 적용 실패: %s", name)
    log.info("테마: %s", t.id)
    return t