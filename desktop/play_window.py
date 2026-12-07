"""놀아주기 창: 간식 주기 + 미니게임 3가지 (가위바위보, 반응속도, 업다운)."""

from __future__ import annotations

import random
import time

from typing import Callable

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QFont, QGuiApplication
from PySide6.QtWidgets import (
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from desktop import theme
from desktop.character import load_pixmap
from desktop.play_hud import (
    TAB_REACTION, TAB_RPS, TAB_SNACK, TAB_UPDOWN, play_code, play_ticker, play_tip, record_tiles,
)
from desktop.settings_hud import nav_accent
from desktop.settings_shell import (
    Chip, CrtOverlay, FooterLabel, HardPanel, HeaderBase, MonitorCard, NavCard, NavRail, SectionTitle, StatusCard,
    is_retro,
)
from desktop.theme_apply import hazard_strip
from desktop.ui_logic import find_character_image
from logic_core.play import FREE_SNACKS_PER_DAY, SNACKS, Outcome, PlayBook, UpDown
from logic_core.version import __version__

__all__ = ["PlayWindow", "TAB_SNACK", "TAB_RPS", "TAB_REACTION", "TAB_UPDOWN"]

WAIT_CLASSIC = "QPushButton { font-size: 18px; padding: 24px; background: #C0392B; color: white; border-radius: 10px; }"
GO_CLASSIC = "QPushButton { font-size: 18px; padding: 24px; background: #27AE60; color: white; border-radius: 10px; }"
IDLE_CLASSIC = "QPushButton { font-size: 18px; padding: 24px; border-radius: 10px; }"


class PlayWindow(QWidget):
    outcome = Signal(object)

    def __init__(self, book: PlayBook, energy, parent=None, name: Callable[[], str] = lambda: "방부"):
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.book = book
        self.energy = energy
        self.char_name = name
        self.setWindowTitle("방부와 놀아주기")
        self.setObjectName("PlayWindow")

        # 클래식용 (레트로에서는 숨고 HUD가 대신 보여 줌)
        self.header = QLabel()
        self.header.setWordWrap(True)
        self.header.setObjectName("PlayHeader")
        self.status = QLabel("무엇을 할까요?")
        self.status.setWordWrap(True)
        self.status.setObjectName("PlayStatus")

        self.tabs = QTabWidget()
        self.tabs.setObjectName("HudTabs")
        self.tabs.addTab(self._snack_tab(), TAB_SNACK)
        self.tabs.addTab(self._rps_tab(), TAB_RPS)
        self.tabs.addTab(self._reaction_tab(), TAB_REACTION)
        self.tabs.addTab(self._updown_tab(), TAB_UPDOWN)

        # ── 레트로 HUD ──
        self.ticker = hazard_strip(self, label="LIVE // PLAY ZONE", height=28)
        self.hud = HeaderBase("PLAY ZONE")
        self.chip_points = self.hud.add_chip(Chip("P", theme.LIME, text_color=theme.LIME))
        self.chip_snack = self.hud.add_chip(Chip("S", theme.CYAN))
        self.chip_energy = self.hud.add_chip(Chip("⚡", "#FBBF24"))
        self.chip_points.setToolTip("간식 포인트")
        self.chip_snack.setToolTip("오늘 남은 기본 간식 효과")
        self.chip_energy.setToolTip("방부 에너지 (15 미만이면 놀기 전에 간식이 필요해요)")
        self.nav = NavRail()
        for i in range(self.tabs.count()):
            tab = self.tabs.tabText(i)
            self.nav.add_card(NavCard(play_code(tab, i), tab, nav_accent(i)))
        self.nav.selected.connect(self.tabs.setCurrentIndex)
        self.section = SectionTitle()
        self.panel = HardPanel(shadow=theme.LIME, radius=24, pad=16)
        self.panel.body.addWidget(self.tabs)
        self.monitor = MonitorCard(buttons=False)
        self.records = StatusCard(title="플레이 기록", subtitle="타일을 누르면 그 게임으로 가요", rescan_text="")
        self.records.open_tab.connect(self._goto)
        self.right = QWidget()
        right_box = QVBoxLayout(self.right)
        right_box.setContentsMargins(0, 0, 0, 0)
        right_box.setSpacing(16)
        right_box.addWidget(self.monitor, 1)
        right_box.addWidget(self.records)
        self.right.setFixedWidth(300)
        self.footer = FooterLabel(__version__, title="BUTLER PLAY ZONE", tail="MINI GAME")

        center = QVBoxLayout()
        center.setSpacing(10)
        center.addWidget(self.section)
        center.addWidget(self.panel, 1)
        body = QHBoxLayout()
        body.setSpacing(18)
        body.addWidget(self.nav)
        body.addLayout(center, 1)
        body.addWidget(self.right)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(self.ticker)
        layout.addWidget(self.hud)
        layout.addWidget(self.header)
        layout.addLayout(body, 1)
        layout.addWidget(self.status)
        layout.addWidget(self.footer)
        self._outer = layout
        self.crt = CrtOverlay(self)

        self._last: Outcome | None = None
        self._sized = False
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.refresh_theme()

    # ── 테마 / HUD ────────────────────────────────────────
    def refresh_theme(self) -> None:
        retro = is_retro()
        for w in (self.hud, self.nav, self.section, self.footer):
            w.setVisible(retro)
        for w in (self.header, self.status):
            w.setVisible(not retro)
        self.tabs.tabBar().setVisible(not retro)
        self.panel.refresh()
        self.monitor.refresh()
        self.records.refresh()
        self.crt.setVisible(retro)
        self._outer.setContentsMargins(*((16, 14, 16, 12) if retro else (9, 9, 9, 9)))
        self.header.setStyleSheet("" if retro else "color:#2F5E5A; font-weight:600;")
        self.status.setStyleSheet("" if retro else "color:#555; padding:4px;")
        screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        if retro and (self.width() < 900 or not self._sized):
            self.resize(min(1180, screen.width() - 40), min(740, screen.height() - 60))
        elif not retro and (self.width() >= 900 or not self._sized):
            self.resize(440, 420)
        self._sized = True
        self._update_right()
        self._on_tab_changed(self.tabs.currentIndex())
        self.refresh()

    def _update_right(self) -> None:
        want = is_retro() and self.width() >= 1000
        if want == self.right.isHidden():
            self.right.setVisible(want)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.crt.setGeometry(self.rect())
        if self.crt.isVisible():
            self.crt.raise_()
        self._update_right()

    def _goto(self, tab: str) -> None:
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == tab:
                self.tabs.setCurrentIndex(i)

    def _pixmap(self, emotion: str, size: int):
        try:
            path = find_character_image(emotion)
            return load_pixmap(path, size) if path else None
        except Exception:
            return None

    def _show_monitor(self, emotion: str, speech: str) -> None:
        text, color = theme.MOOD_CHIPS.get(emotion, theme.MOOD_CHIPS["neutral"])
        self.monitor.show_state(text, color, self._pixmap(emotion, 118), speech)

    def _on_tab_changed(self, index: int) -> None:
        self._reset_reaction()
        if index < 0:
            return
        tab = self.tabs.tabText(index)
        self.nav.set_current(index)
        self.section.set(tab, play_code(tab, index).split(" //")[0], play_tip(tab))
        self._last = None
        self._show_monitor("neutral", f"웅나! ({play_tip(tab)})")

    def open_tab(self, name: str | None) -> None:
        for i in range(self.tabs.count()):
            if self.tabs.tabText(i) == name:
                self.tabs.setCurrentIndex(i)
        self.refresh()
        self.show()
        self.raise_()
        self.activateWindow()

    def refresh(self) -> None:
        if is_retro():
            name = self.char_name()
            self.hud.set_name(name)
            try:
                energy = int(self.energy())
            except Exception:
                energy = None
            tired = energy is not None and energy < 15
            self.hud.set_status("너무 지쳤어요 // 간식 먼저 주세요" if tired else "PLAY LINK // 놀 준비 완료", not tired)
            self.hud.avatar.set_pixmap(self._pixmap("neutral", 40))
            self.chip_points.set_text(f"{self.book.points}P")
            self.chip_snack.set_text(f"간식 {self.book.free_left()}/{FREE_SNACKS_PER_DAY}")
            self.chip_energy.set_text(f"에너지 {energy}" if energy is not None else "에너지 -",
                                      theme.PINK if tired else theme.CREAM)
            self.ticker.set_messages(play_ticker(self.book, name))
            tiles = record_tiles(self.book)
            self.records.set_tiles(tiles, f"{self.book.points}P")
        self.header.setText(f"간식 포인트 {self.book.points} · 오늘 기본 간식 {self.book.free_left()}/{FREE_SNACKS_PER_DAY}번 남음 "
                            f"· 오늘 게임 포인트 {self.book.game_points_left()}점 더 모을 수 있음")
        for snack, button in self.snack_buttons:
            if snack.price:
                button.setEnabled(self.book.points >= snack.price)

    def _emit(self, out: Outcome) -> None:
        self.status.setText(out.text)
        self._last = out
        if is_retro():
            self._show_monitor(out.emotion, out.text)
        self.outcome.emit(out)
        self.refresh()

    def _tired(self) -> bool:
        out = self.book.can_play(self.energy())
        if out:
            self._emit(out)
            return True
        return False

    # ── 간식 ──────────────────────────────────────────────
    def _snack_tab(self) -> QWidget:
        w = QWidget()
        grid = QGridLayout(w)
        self.snack_buttons = []
        btn_font = QFont()
        btn_font.setPointSize(11)
        btn_font.setBold(True)
        for i, snack in enumerate(SNACKS):
            label = f"{snack.emoji}\n{snack.name}" + (f"\n{snack.price}P" if snack.price else "\n기본")
            b = QPushButton(label)
            b.setMinimumHeight(92)
            b.setFont(btn_font)
            b.setObjectName("GameBtn")
            b.setToolTip("기본 간식: 하루 3번까지 효과" if not snack.price else f"간식 포인트 {snack.price}점")
            b.clicked.connect(lambda *_, s=snack.id: self._emit(self.book.feed(s)))
            grid.addWidget(b, i // 3, i % 3)
            self.snack_buttons.append((snack, b))
        note = QLabel("포인트는 집중 모드를 끝내거나(5분마다 1점) 게임에서 이기면 쌓여요.")
        note.setWordWrap(True)
        note.setStyleSheet(f"color:{theme.current().quiet};")
        grid.addWidget(note, 2, 0, 1, 3)
        return w

    # ── 가위바위보 ────────────────────────────────────────
    def _rps_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("방부랑 가위바위보! 이기면 1포인트."))
        row = QHBoxLayout()
        big_font = QFont()
        big_font.setPointSize(15)
        big_font.setBold(True)
        for name, icon in (("가위", "✌"), ("바위", "✊"), ("보", "🖐")):
            b = QPushButton(f"{icon}\n{name}")
            b.setMinimumHeight(120)
            b.setFont(big_font)
            b.setObjectName("GameBtn")
            b.clicked.connect(lambda *_, n=name: None if self._tired() else self._emit(self.book.rps(n)))
            row.addWidget(b)
        v.addLayout(row)
        v.addStretch()
        return w

    # ── 반응속도 ──────────────────────────────────────────
    def _reaction_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel("버튼이 라임색(초록색)으로 바뀌면 최대한 빨리 누르세요! 최고 기록을 깨면 2포인트."))
        self.react_button = QPushButton()
        self.react_button.clicked.connect(self._react_click)
        v.addWidget(self.react_button, 1)
        self.react_timer = QTimer(self)
        self.react_timer.setSingleShot(True)
        self.react_timer.timeout.connect(self._react_go)
        self._react_state = "idle"
        self._react_start = 0.0
        self._reset_reaction()
        return w

    def _set_react_visual(self, state: str) -> None:
        if theme.current().id == "retro":
            names = {"idle": "ReactionBtnIdle", "wait": "ReactionBtnWait", "go": "ReactionBtnGo"}
            self.react_button.setObjectName(names[state])
            self.react_button.style().unpolish(self.react_button)
            self.react_button.style().polish(self.react_button)
        else:
            styles = {"idle": IDLE_CLASSIC, "wait": WAIT_CLASSIC, "go": GO_CLASSIC}
            self.react_button.setStyleSheet(styles[state])

    def _reset_reaction(self) -> None:
        if not hasattr(self, "react_timer"):
            return
        self.react_timer.stop()
        self._react_state = "idle"
        self.react_button.setText("▶ START")
        self._set_react_visual("idle")

    def _react_click(self) -> None:
        if self._react_state == "idle":
            if self._tired():
                return
            self._react_state = "wait"
            self.react_button.setText("WAIT… (기다려요)")
            self._set_react_visual("wait")
            self.react_timer.start(random.randint(1500, 4000))
        elif self._react_state == "wait":
            self.react_timer.stop()
            self._reset_reaction()
            self._emit(self.book.reaction(None))
        elif self._react_state == "go":
            ms = int((time.perf_counter() - self._react_start) * 1000)
            self._reset_reaction()
            self.react_button.setText(f"{ms}ms — 다시 하려면 클릭")
            self._emit(self.book.reaction(ms))

    def _react_go(self) -> None:
        self._react_state = "go"
        self.react_button.setText("NOW!! 지금 클릭!")
        self._set_react_visual("go")
        self._react_start = time.perf_counter()

    # ── 숫자 맞히기 ───────────────────────────────────────
    def _updown_tab(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.addWidget(QLabel(f"방부가 1~100 중 숫자 하나를 생각했어요. {UpDown.TRIES}번 안에 맞혀 보세요!"))
        self.updown_hint = QLabel("")
        font = QFont(self.updown_hint.font())
        font.setPointSize(14)
        font.setBold(True)
        self.updown_hint.setFont(font)
        v.addWidget(self.updown_hint)
        row = QHBoxLayout()
        self.updown_input = QLineEdit()
        self.updown_input.setPlaceholderText("숫자 입력 후 Enter")
        self.updown_input.returnPressed.connect(self._guess)
        go = QPushButton("확인")
        go.clicked.connect(self._guess)
        new = QPushButton("새 게임")
        new.clicked.connect(self._new_updown)
        row.addWidget(self.updown_input, 1)
        row.addWidget(go)
        row.addWidget(new)
        v.addLayout(row)
        v.addStretch()
        self.updown: UpDown | None = None
        return w

    def _new_updown(self) -> None:
        if self._tired():
            return
        self.updown = UpDown(self.book)
        self.updown_hint.setText("생각했어요! 몇일까요?")
        self.updown_input.setFocus()

    def _guess(self) -> None:
        text = self.updown_input.text().strip()
        self.updown_input.clear()
        if self.updown is None or self.updown.done:
            self._new_updown()
            if self.updown is None:
                return
        try:
            n = int(text)
        except ValueError:
            self.updown_hint.setText("숫자로 넣어 주세요!")
            return
        out = self.updown.guess(n)
        self.updown_hint.setText(out.text)
        self._emit(out)