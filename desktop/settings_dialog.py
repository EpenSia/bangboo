"""방부 설정 창 (탭 구조).

탭: 단축키(전역 단축키) / 기억(사실·일 보기·고치기·지우기) / API 키 / 캐릭터(이름·성격·말소리) / 목소리(말소리를 실제 소리로) / 음성 명령(호출어) / MCP(다른 프로그램의 도구) / 외형(감정별 그림) / 앱(실행할 앱 등록) / 웹·문서(즐겨찾기·브라우저·문서 폴더) / 보안(감시·발견·격리) / 청소(임시 파일·메모리) / 문서 검색(RAG 폴더) / 일반(자동 실행·모델·예산·알림 규칙, 맨 앞)
"""

from __future__ import annotations

from datetime import date

from PySide6.QtCore import QByteArray, QDate, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QTabWidget, QVBoxLayout, QWidget, QScrollArea, QFrame,
)

from desktop.appearance import AppearanceStore
from desktop.hotkey_tab import HotkeyTab
from desktop import theme
from desktop.theme import accent as theme_accent
from desktop.character import load_pixmap
from desktop.settings_hud import NAV_META, nav_accent, nav_code, nav_tip, status_tiles, ticker_messages, tiles_score
from desktop.settings_shell import (
    MOODS, CrtOverlay, FooterLabel, HardPanel, HudHeader, MonitorCard, NavCard, NavRail, SectionTitle, StatusCard, is_retro,
)
from desktop.theme_apply import hazard_strip
from desktop.memory_tab import MemoryTab
from desktop.settings_tabs import (
    AppearanceTab, AppsTab, CharacterTab, CleanupTab, DocumentsTab, GeneralTab, ListenTab, McpTab, SecurityTab, VoiceTab, WebTab,
)
from desktop.ui_logic import find_character_image
from desktop.ui_logic import (
    TAB_API, TAB_APPEARANCE, TAB_APPS, TAB_CHARACTER, TAB_CLEANUP, TAB_GENERAL, TAB_RAG, TAB_SECURITY, TAB_VOICE, TAB_LISTEN, TAB_MCP,
    TAB_HOTKEY, TAB_MEMORY, TAB_WEB,
)
from logic_core.keystore import KeyStore, KeyStoreError, validate_api_key
from logic_core.security.scanner import SecurityScanner
from logic_core.settings import Settings
from logic_core.version import __version__

CONSOLE_URL = "https://platform.claude.com/settings/keys"


class ApiKeyTab(QWidget):
    key_changed = Signal(object)   # 새 키(str) 또는 삭제 시 None

    def __init__(self, store: KeyStore):
        super().__init__()
        self.store = store

        self.status = QLabel()
        self.status.setWordWrap(True)

        self.key_input = QLineEdit()
        self.key_input.setPlaceholderText("sk-ant-로 시작하는 키를 붙여 넣으세요")
        self.key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.show_key = QCheckBox("키 보기")
        self.show_key.toggled.connect(
            lambda on: self.key_input.setEchoMode(QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password)
        )
        key_row = QHBoxLayout()
        key_row.addWidget(self.key_input)
        key_row.addWidget(self.show_key)

        self.has_expiry = QCheckBox("만료일이 있어요 (Console의 API 키 목록에서 확인)")
        self.expiry = QDateEdit()
        self.expiry.setCalendarPopup(True)
        self.expiry.setDisplayFormat("yyyy-MM-dd")
        self.expiry.setDate(QDate.currentDate().addDays(30))
        self.expiry.setEnabled(False)
        self.has_expiry.toggled.connect(self.expiry.setEnabled)

        help_label = QLabel(
            f"키는 <a href='{CONSOLE_URL}'>Claude Console → API keys</a>에서 만들 수 있어요.<br>"
            "키는 파일이 아니라 <b>Windows 자격 증명 관리자</b>에 안전하게 저장돼요."
        )
        help_label.setOpenExternalLinks(True)
        help_label.setWordWrap(True)

        self.save_button = QPushButton("확인 후 저장")
        self.save_button.clicked.connect(self._save)
        self.delete_button = QPushButton("등록된 키 삭제")
        self.delete_button.clicked.connect(self._delete)
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(self.delete_button)
        buttons.addWidget(self.save_button)

        form = QFormLayout()
        form.addRow("새 키", key_row)
        form.addRow("", self.has_expiry)
        form.addRow("만료일", self.expiry)

        layout = QVBoxLayout(self)
        layout.addWidget(self.status)
        layout.addSpacing(8)
        layout.addLayout(form)
        layout.addWidget(help_label)
        layout.addStretch()
        layout.addLayout(buttons)

        self.refresh()

    def refresh(self) -> None:
        try:
            key = self.store.get_key()
        except KeyStoreError as e:
            self.status.setText(f"⚠ {e}")
            self.delete_button.setEnabled(False)
            return
        info = self.store.info()
        if not key:
            self.status.setText("등록된 키가 없어요. 아래에 키를 넣어 주세요.")
            self.delete_button.setEnabled(False)
            return
        self.delete_button.setEnabled(True)
        lines = [f"등록된 키: <b>{info.hint or '(알 수 없음)'}</b>"]
        if info.registered_at:
            lines.append(f"등록일: {info.registered_at}")
        days = info.days_left()
        if days is None:
            lines.append("만료일: 없음")
        elif days < 0:
            lines.append(f"만료일: {info.expires_at} <span style='color:#C0392B'>(만료됨)</span>")
        else:
            color = "#C0392B" if days <= 7 else theme_accent()
            lines.append(f"만료일: {info.expires_at} <span style='color:{color}'>(D-{days})</span>")
        self.status.setText("<br>".join(lines))

    def _save(self) -> None:
        key = self.key_input.text().strip()
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            ok, message = validate_api_key(key)
        except Exception as e:   # anthropic 미설치 등
            ok, message = False, f"확인 중 오류가 났어요 ({type(e).__name__}: {e})"
        finally:
            QGuiApplication.restoreOverrideCursor()
        if not ok:
            QMessageBox.warning(self, "방부", message)
            return

        expires = None
        if self.has_expiry.isChecked():
            d = self.expiry.date()
            expires = date(d.year(), d.month(), d.day())
        try:
            self.store.save_key(key, expires)
        except KeyStoreError as e:
            QMessageBox.warning(self, "방부", str(e))
            return

        self.key_input.clear()
        self.show_key.setChecked(False)
        self.refresh()
        self.key_changed.emit(key)
        QMessageBox.information(self, "방부", f"{message}\n키를 저장했어요. 이제 .env에 키를 두지 않아도 돼요.")

    def _delete(self) -> None:
        answer = QMessageBox.question(self, "방부", "등록된 키를 삭제할까요?\n삭제하면 새 키를 넣기 전까지 방부가 대답할 수 없어요.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.store.delete_key()
        self.refresh()
        self.key_changed.emit(None)


class SettingsDialog(QDialog):
    key_changed = Signal(object)          # 새 API 키 또는 None
    profile_changed = Signal(object)      # CharacterProfile
    appearance_changed = Signal()
    apps_changed = Signal()
    web_changed = Signal()
    security_changed = Signal(bool)
    security_scan_requested = Signal()
    cleanup_changed = Signal()
    rag_changed = Signal(bool)
    reindex_requested = Signal()
    general_changed = Signal()
    tts_changed = Signal()
    voice_preview_requested = Signal()
    voice_cache_clear_requested = Signal()
    listen_changed = Signal()
    mcp_changed = Signal()
    mcp_reconnect_requested = Signal()
    hotkeys_changed = Signal()
    hotkeys_editing = Signal(bool)

    def __init__(self, store: KeyStore, settings: Settings, appearance: AppearanceStore,
                 scanner: SecurityScanner, parent=None, first_run: bool = False, defender=None,
                 index=None, indexer_running=lambda: False, usage=None, list_voices=None, list_edge_voices=None,
                 mic_level=None, semantic=None, mcp=None, memory=None):
        super().__init__(parent)
        self._saved_geometry: QByteArray | None = None
        self._size_locked = False
        self.setWindowTitle("방부 설정")
        self.setMinimumWidth(560)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)   # 캐릭터 창(항상 위)에 가려지지 않게

        self.tabs = QTabWidget()
        self.api_tab = ApiKeyTab(store)
        self.api_tab.key_changed.connect(self.key_changed)
        if usage is not None:
            self.general_tab = GeneralTab(settings, usage)
            self.general_tab.general_changed.connect(self.general_changed)
            self.tabs.addTab(self.general_tab, TAB_GENERAL)
        self.tabs.addTab(self.api_tab, TAB_API)
        self.character_tab = CharacterTab(settings)
        self.character_tab.profile_changed.connect(self.profile_changed)
        self.tabs.addTab(self.character_tab, TAB_CHARACTER)
        self.voice_tab = None
        if list_voices is not None:
            self.voice_tab = VoiceTab(settings, list_voices, list_edge_voices)
            self.voice_tab.tts_changed.connect(self.tts_changed)
            self.voice_tab.preview_requested.connect(self.voice_preview_requested)
            self.voice_tab.cache_clear_requested.connect(self.voice_cache_clear_requested)
            self.tabs.addTab(self.voice_tab, TAB_VOICE)
        self.listen_tab = None
        if mic_level is not None:
            self.listen_tab = ListenTab(settings, mic_level)
            self.listen_tab.listen_changed.connect(self.listen_changed)
            self.tabs.addTab(self.listen_tab, TAB_LISTEN)
        self.appearance_tab = AppearanceTab(appearance)
        self.appearance_tab.appearance_changed.connect(self.appearance_changed)
        self.tabs.addTab(self.appearance_tab, TAB_APPEARANCE)
        self.apps_tab = AppsTab(settings)
        self.apps_tab.apps_changed.connect(self.apps_changed)
        self.tabs.addTab(self.apps_tab, TAB_APPS)
        self.web_tab = WebTab(settings)
        self.web_tab.web_changed.connect(self.web_changed)
        self.tabs.addTab(self.web_tab, TAB_WEB)
        self.security_tab = SecurityTab(scanner, defender)
        self.security_tab.security_changed.connect(self.security_changed)
        self.security_tab.scan_requested.connect(self.security_scan_requested)
        self.tabs.addTab(self.security_tab, TAB_SECURITY)
        self.cleanup_tab = CleanupTab(settings)
        self.cleanup_tab.cleanup_changed.connect(self.cleanup_changed)
        self.tabs.addTab(self.cleanup_tab, TAB_CLEANUP)
        if index is not None:
            self.docs_tab = DocumentsTab(settings, index, indexer_running, semantic)
            self.docs_tab.rag_changed.connect(self.rag_changed)
            self.docs_tab.reindex_requested.connect(self.reindex_requested)
            self.tabs.addTab(self.docs_tab, TAB_RAG)
        self.mcp_tab = None
        if mcp is not None:
            self.mcp_tab = McpTab(settings, mcp)
            self.mcp_tab.mcp_changed.connect(self.mcp_changed)
            self.mcp_tab.reconnect_requested.connect(self.mcp_reconnect_requested)
            self.tabs.addTab(self.mcp_tab, TAB_MCP)
        self.hotkey_tab = HotkeyTab(settings)
        self.hotkey_tab.hotkeys_changed.connect(self.hotkeys_changed)
        self.hotkey_tab.editing.connect(self.hotkeys_editing)
        self.tabs.addTab(self.hotkey_tab, TAB_HOTKEY)
        self.memory_tab = None
        if memory is not None:
            self.memory_tab = MemoryTab(memory)
            self.tabs.addTab(self.memory_tab, TAB_MEMORY)

        intro = QLabel(
            "방부를 깨우려면 Claude API 키가 필요해요. 키를 등록해 주세요!" if first_run else ""
        )
        intro.setVisible(first_run)

        self._intro = intro
        self._wrap_pages_in_scroll()
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.close)

        # ── 레트로 HUD 껍데기 (클래식에서는 숨고 원래 탭 모양) ──
        self._store, self._settings, self._usage = store, settings, usage
        self._mood = "idle"
        self.tabs.setObjectName("HudTabs")
        self.ticker = hazard_strip(self, label="LIVE // SETTINGS", height=28)
        self.header = HudHeader(__version__)
        self.header.crt_toggled.connect(self._set_crt)
        self.nav = NavRail()
        for i in range(self.tabs.count()):
            name = self.tabs.tabText(i)
            self.nav.add_card(NavCard(nav_code(name, i), name, nav_accent(i)))
        self.nav.selected.connect(self.tabs.setCurrentIndex)
        self.section = SectionTitle()
        self.main_panel = HardPanel(shadow=theme.LIME, radius=24, pad=16)
        self.main_panel.body.addWidget(self.tabs)
        self.monitor = MonitorCard()
        self.monitor.mood_changed.connect(self._set_mood)
        self.status_card = StatusCard()
        self.status_card.open_tab.connect(self.open_tab)
        self.status_card.rescan.connect(self.refresh_hud)
        self.right = QWidget()
        right_box = QVBoxLayout(self.right)
        right_box.setContentsMargins(0, 0, 0, 0)
        right_box.setSpacing(16)
        right_box.addWidget(self.monitor, 3)
        right_box.addWidget(self.status_card)
        right_box.addStretch(0)
        self.right.setFixedWidth(312)
        self.footer = FooterLabel(__version__)

        center = QVBoxLayout()
        center.setSpacing(10)
        center.addWidget(self.section)
        center.addWidget(self.main_panel, 1)
        body = QHBoxLayout()
        body.setSpacing(18)
        body.addWidget(self.nav)
        body.addLayout(center, 1)
        body.addWidget(self.right)
        bottom = QHBoxLayout()
        bottom.addWidget(self.footer, 1)
        bottom.addWidget(close)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(self.ticker)
        layout.addWidget(self.header)
        layout.addWidget(intro)
        layout.addLayout(body, 1)
        layout.addLayout(bottom)
        self._outer = layout

        self.crt = CrtOverlay(self)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        for sig in (self.key_changed, self.profile_changed, self.appearance_changed, self.general_changed,
                    self.tts_changed, self.listen_changed, self.mcp_changed, self.rag_changed, self.hotkeys_changed):
            sig.connect(lambda *_: self.refresh_hud())
        self.refresh_theme()

    def open_tab(self, name: str | None = None) -> None:
        """name이 없거나 ""이면 지금 탭 그대로 연다."""
        for i in range(self.tabs.count()):
            if name and self.tabs.tabText(i) == name:
                self.tabs.setCurrentIndex(i)
        self.api_tab.refresh()
        self._restore_size()
        self.refresh_hud()
        self.show()
        self.raise_()
        self.activateWindow()

    def _restore_size(self) -> None:
        """다시 열 때 창 크기가 바뀌며 아래가 하얗게 비는 문제 방지.
        Qt는 크기를 직접 정한 적 없는 창을 열 때마다 adjustSize()로 다시 계산하는데,
        두 번째부터는 계산값이 달라져 Windows 창 틀과 내용 크기가 어긋난다.
        → 처음 한 번 크기를 '확정'하고, 이후엔 닫을 때 저장한 크기로 되돌린다."""
        if self.isVisible():   # 이미 열려 있으면(타일로 탭 이동 등) 크기를 건드리지 않음
            return
        if self._saved_geometry is not None and self.restoreGeometry(self._saved_geometry):
            return
        if not self._size_locked:
            screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            if is_retro():   # HUD는 3단 구성이라 넉넉한 크기로 시작
                self.resize(min(1420, screen.width() - 40), min(920, screen.height() - 60))
            else:
                self.adjustSize()
                self.resize(min(self.width(), screen.width() - 40), min(self.height(), screen.height() - 60))
            self._size_locked = True   # resize()로 WA_Resized가 켜져 이후 자동 재계산 안 함

    def _wrap_pages_in_scroll(self) -> None:
        """탭 내용을 스크롤 영역에 넣는다. 긴 탭(보안·목소리 등)의 최소 높이 때문에
        창을 세로로 줄일 수 없거나 화면 밖으로 넘치던 문제 방지."""
        current = self.tabs.currentIndex()
        for i in range(self.tabs.count()):
            page, name = self.tabs.widget(i), self.tabs.tabText(i)
            scroll = QScrollArea()
            scroll.setObjectName("PageScroll")
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            scroll.viewport().setAutoFillBackground(False)
            self.tabs.removeTab(i)
            page.setAutoFillBackground(False)
            scroll.setWidget(page)
            self.tabs.insertTab(i, scroll, name)
        self.tabs.setCurrentIndex(max(0, current))

    # ── HUD ──────────────────────────────────────────────
    def refresh_theme(self) -> None:
        """테마가 바뀌면 불린다: 레트로면 HUD 껍데기, 클래식이면 원래 탭."""
        retro = is_retro()
        for w in (self.header, self.nav, self.section, self.footer):
            w.setVisible(retro)
        self.tabs.tabBar().setVisible(not retro)
        self.main_panel.refresh()
        self.monitor.refresh()
        self.status_card.refresh()
        self._outer.setContentsMargins(*((16, 14, 16, 12) if retro else (9, 9, 9, 9)))
        self._intro.setStyleSheet(f"color:{theme.ORANGE}; font-weight:800;" if retro else "")
        if retro and self.isVisible() and self.width() < 1180:   # 클래식 크기로 열려 있다가 바뀐 경우 넓혀 준다
            screen = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            self.resize(min(1420, screen.width() - 40), max(self.height(), min(860, screen.height() - 60)))
        self._update_right_visibility()
        self._set_crt(self.header.crt.isChecked())
        self._on_tab_changed(self.tabs.currentIndex())
        self.refresh_hud()

    def _update_right_visibility(self) -> None:
        want = is_retro() and self.width() >= 1180   # 좁으면 오른쪽 패널은 접는다
        if want == self.right.isHidden():
            self.right.setVisible(want)

    def _set_crt(self, on: bool) -> None:
        self.crt.setVisible(on and is_retro())
        if self.crt.isVisible():
            self.crt.setGeometry(self.rect())
            self.crt.raise_()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.crt.setGeometry(self.rect())
        self._update_right_visibility()

    def _on_tab_changed(self, index: int) -> None:
        if index < 0:
            return
        name = self.tabs.tabText(index)
        self.nav.set_current(index)
        self.section.set(name, NAV_META.get(name, (name.upper(), ""))[0], nav_tip(name))
        if self._mood == "idle":
            self._set_mood("idle")

    def _set_mood(self, key: str) -> None:
        self._mood = key
        name = self._settings.character.name
        if key == "happy":
            speech = f"웅나나~♪ ({name}, 설정 만져 주는 거 좋아요!)"
        elif key == "alert":
            speech = "웅나!! (보안·MCP 권한은 신중하게! 모르는 서버는 '허락받기'로 두세요)"
        else:
            speech = f"웅나! ({nav_tip(self.tabs.tabText(self.tabs.currentIndex()))})"
        emotion = MOODS.get(key, MOODS["idle"])[0]
        self.monitor.set_mood(key, self._character_pixmap(emotion, 118), speech)

    def _character_pixmap(self, emotion: str, size: int):
        try:
            path = find_character_image(emotion)
            return load_pixmap(path, size) if path else None
        except Exception:
            return None

    def _has_key(self) -> bool:
        try:
            return bool(self._store.get_key())
        except Exception:
            return False

    def refresh_hud(self) -> None:
        """이름·키·사용량·기능 상태를 다시 읽어 헤더·전광판·타일·내비 점에 반영."""
        if not is_retro():
            return
        has_key = self._has_key()
        calls, cost = 0, None
        if self._usage is not None:
            try:
                calls = sum(u.calls for u in self._usage.month().values())
                cost = self._usage.month_cost()
            except Exception:
                pass
        name = self._settings.character.name
        self.header.set_info(name, has_key, calls, cost)
        self.header.avatar.set_pixmap(self._character_pixmap("neutral", 40))
        self.ticker.set_messages(ticker_messages(self._settings, has_key, calls, cost))
        tabs = [self.tabs.tabText(i) for i in range(self.tabs.count())]
        tiles = status_tiles(self._settings, has_key, tabs)
        self.status_card.set_tiles(tiles, tiles_score(tiles))
        on_tabs = {t.tab for t in tiles if t.on}
        for i, card in enumerate(self.nav.cards):
            card.set_dot(tabs[i] in on_tabs)
        self.monitor.set_name(name)
        self._set_mood(self._mood)

    def hideEvent(self, event) -> None:
        self._saved_geometry = QByteArray(self.saveGeometry())
        super().hideEvent(event)
