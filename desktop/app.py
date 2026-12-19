"""방부 상주 앱 (트레이 + 캐릭터 창 + 설정 창).

    python -m desktop          (콘솔 창과 함께 실행: 오류 메시지 확인용)
    pythonw -m desktop         (콘솔 창 없이 실행)

API 키는 설정 창에서 등록하면 Windows 자격 증명 관리자에 저장된다.
예전처럼 .env에 키가 있으면 그것도 쓸 수 있다 (설정 창에서 등록하라고 안내함).
"""

from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from datetime import date, datetime

from dotenv import load_dotenv
from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QSystemTrayIcon

from desktop.character import CharacterWindow, load_pixmap
from desktop.approval_dialog import BatchApprovalDialog
from desktop.mcp_wizard import ConnectWizard, TokenDialog
from desktop import command_catalog
from desktop.fullscreen import idle_seconds, is_fullscreen_app_active
from desktop.appearance import AppearanceStore
from desktop.settings_dialog import SettingsDialog
from desktop.single_instance import SingleInstanceServer, notify_running_instance
from desktop.ui_logic import (
    wants_play, wants_quit, HOTKEY_MESSAGES, QUICK_ACTIONS, SETTINGS_COMMANDS, TAB_HOTKEY, TAB_MEMORY, wants_chat_log, TAB_API, TAB_APPEARANCE, TAB_APPS, TAB_CHARACTER, TAB_CLEANUP, TAB_GENERAL, TAB_RAG,
    TAB_LISTEN, TAB_MCP, TAB_SECURITY, TAB_VOICE, TAB_WEB,
    find_character_image,
    needs_dialog,
    sources_line,
    fit_bubble,
    settings_target,
    voice_toggle,
)
from desktop.listen import MicListener
from desktop.chatlog_window import ChatLogWindow
from desktop.effects import play_fx
from desktop import theme
from desktop.theme_apply import apply_theme
from desktop.site_confirm import SiteConfirmDialog
from desktop.play_window import TAB_RPS, TAB_SNACK, PlayWindow
from desktop.hotkeys import HotkeyController
from desktop.clipboard_bridge import ClipboardBridge, GuiCaller
from desktop.screen_watch import ForegroundTracker, OwnWindowHider
from desktop.voice import VoicePlayer
from desktop.worker import ApprovalBridge, TalkWorker
from logic_core.abilities.apps import make_launch_tool
from logic_core.chat import build_tools, llm_writer, refresh_web_tools
from logic_core.commands import handle_command, is_command
from logic_core.abilities.web import SearchScope, make_limit_sites_tool
from logic_core.core import AnthropicLLM, LogicCore, summarize_tools
from logic_core.errors import describe_error
from logic_core.keystore import KeyStore, resolve_api_key
from logic_core.logs import get_logger, setup_logging
from logic_core.paths import ensure_std_streams, own_paths, prepare_user_dir
from logic_core.persona import CharacterProfile, make_example
from logic_core.reminders import DueReminder, ReminderStore, alarm_text
from logic_core.reminders import describe as describe_reminder
from logic_core.settings import Settings
from logic_core.abilities.cleanup import AutoCleaner, CleanupReportTrigger
from logic_core.abilities.weather import get_weather
from logic_core.proactive import (
    farewell_text,
    BreakReminderTrigger, DailyBriefingTrigger, LonelyTrigger, LowEnergyTrigger, WeatherLine, greeting_reason, greeting_text,
)
from logic_core.rag.assistant import RagIndexer, register_rag_tools
from logic_core.rag.semantic import SemanticIndex
from logic_core.rag.index import DocumentIndex
from logic_core.security.assistant import SecurityTrigger, register_security_tools
from logic_core.security.defender import DefenderStatusCache, DefenderTrigger
from logic_core.security.scanner import ScanLoop, SecurityScanner
from logic_core.triggers import KeyExpiryTrigger, Notice, NoticeManager
from logic_core.updates import UpdateChecker, UpdateTrigger
from logic_core.usage import DEFAULT_MODEL, BudgetTrigger, UsageTracker, make_usage_tool, over_budget
from logic_core.version import __version__

log = get_logger("app")
from logic_core.speech import make_speech
from logic_core.listen import WakeController, WhisperTranscriber, prompt_hint
from logic_core.mcp import McpManager, SecretStore, ServerStatus
from logic_core.browser import make_current_page_tool
from logic_core.attachments import (
    DEFAULT_REQUEST as DEFAULT_ATTACH_REQUEST, accepted_paths, merge_folders, split_folders,
)
from logic_core.abilities.connect import make_suggest_connection_tool
from logic_core.chatlog import ChatLog
from logic_core.mcp_presets import (
    add_folder as add_config_folder, ask_phrase, config_folders, configured as configured_preset, find as find_preset,
    guess_folder, preset_for_config, same_path,
)

TOKEN_OFFER = "__token__"     # 대답 뒤 '새 토큰 넣기'를 물어볼 때 (_pending_offer의 첫 칸)
from logic_core.play import SNACKS, PlayBook
from logic_core.imports import preload
from logic_core.anniversary import AnniversaryTrigger
from logic_core.memory_admin import MemoryEditor, make_forget_tool, make_search_memory_tool
from logic_core.focus import FocusTimer, make_focus_tool, minutes_text, parse_focus_command, start_text
from logic_core.clipboard import make_clipboard_tools
from logic_core.screen import ScreenSettings, encode as encode_image, make_screen_tool
from logic_core.webpage import WebSettings, make_read_page_tool
from logic_core.tools import Tool
from logic_core.tts import EdgeEngine, Synthesizer, WindowsEngine, make_request, should_speak, warmup_texts

# 상주 앱에서만 쓰는 명령 (공통 명령은 logic_core/commands.py)
APP_HELP = [
    ("/option", "설정 창 열기 (/settings, /설정 도 같음). '말투 바꿔줘', '외형 바꿔줘'처럼 말해도 돼요"),
    ("/apps", "설정 창의 '앱' 탭 열기 (실행할 앱 등록)"),
    ("/web", "설정 창의 '웹·문서' 탭 열기 (즐겨찾기 사이트, 브라우저, 문서 폴더)"),
    ("/security", "설정 창의 '보안' 탭 열기 (감시 켜기, 발견 항목, 격리 파일)"),
    ("/clean", "설정 창의 '청소' 탭 열기 (임시 파일 정리, 메모리 현황, 자동 청소)"),
    ("/docs", "설정 창의 '문서 검색' 탭 열기 (방부가 읽을 문서 폴더 등록)"),
    ("/general", "설정 창의 '일반' 탭 열기 (자동 실행, 모델, 예산, 알림 규칙)"),
    ("/usage", "이번 달 API 사용량·예상 비용"),
    ("/dnd", "방해 금지 모드 켜기·끄기 (켜면 긴급 알림만 말해요)"),
    ("/play", "놀아주기 창 (가위바위보·반응속도·숫자 맞히기). '놀자', '가위바위보 하자'도 같음"),
    ("/snack", "간식 주기 (기본 간식은 하루 3번, 특별 간식은 포인트로). '간식 줄게'도 같음"),
    ("/log", "대화 기록 창 열기 (켜 있는 동안 오간 말, 끄면 사라짐. '대화 기록 보여줘'도 같음)"),
    ("/focus", "집중 모드: /focus 25 (25분+휴식 5분), /focus 50 10 4 (50분·10분 4번), /focus stop·pause·resume"),
    ("/mute", "목소리(소리) 켜기·끄기 (/voice: 설정 창의 '목소리' 탭)"),
    ("/listen", "음성 명령(\"방부야, ~해줘\") 켜기·끄기 (/mic: 설정 창의 '음성 명령' 탭)"),
    ("/notice", "먼저 말 걸기 시험 (조용한 시간과 상관없이 지금 기분으로 인사)"),
    ("/debug", "말풍선에 사용한 도구 표시 켜기·끄기"),
    ("/hide", "방부 숨기기 (트레이 아이콘으로 다시 보기)"),
    ("/quit", "방부 종료"),
]


class MissingApiKey(Exception):
    pass


class MissingKeyLLM:
    """키가 없을 때 대신 들어가는 LLM. 부르면 '키 없음' 오류를 낸다."""

    def chat(self, *args, **kwargs):
        raise MissingApiKey("API 키가 아직 없어요.")

    def write(self, *args, **kwargs):
        raise MissingApiKey("API 키가 아직 없어요.")


class BangbooApp(QObject):
    """QObject로 만들어야 다른 스레드에서 온 시그널이 UI 스레드에서 처리된다."""

    talk_requested = Signal(str, object)   # (말, 붙인 파일 경로들) → 작업자 스레드의 TalkWorker.run
    settings_requested = Signal(str)   # 작업자 스레드(open_settings 도구) → UI 스레드 (열 탭 이름)
    mcp_status_changed = Signal()      # MCP 연결 스레드 → UI 스레드 (설정 탭 새로고침)
    mcp_problem = Signal(str, str, str)       # 작업자 스레드(MCP 도구 오류) → UI: (서버, 'auth'|'folder', 경로)
    connection_offer = Signal(str, str, bool)   # 작업자 스레드(suggest_connection) → UI: (프리셋, 이유, 이어서 할지)
    focus_changed = Signal()           # 작업자 스레드(focus_mode 도구) → UI 스레드 (표시·방해 금지 맞추기)
    memory_changed = Signal()          # 작업자 스레드(forget_memory 도구) → UI 스레드 (기억 탭 새로고침)

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.debug = False
        self._dialogs = []   # 열려 있는 결과 창 (참조를 잡아 두지 않으면 바로 사라짐)
        self._quitting = False               # 작별 인사 중 (그동안 들어온 말은 받지 않음)
        self.chatlog = ChatLog()             # 대화 기록: 켜 있는 동안만 메모리에 (끄면 사라짐, 파일에 안 씀)
        self.chatlog_window: ChatLogWindow | None = None
        self.pending_files: list[str] = []          # 끌어다 놓고 아직 보내지 않은 파일
        self._last_request = ""                      # 마지막으로 Claude에게 보낸 말 (연결 뒤 이어서 하려고)
        # 대답 뒤 물어볼 것: (프리셋 또는 TOKEN_OFFER, 이어서 할 말, 경로, 서버 이름)
        self._pending_offer: tuple[str, str, str, str] | None = None
        self._resume: tuple[str, str] | None = None          # 연결 중인 서버 이름, 연결되면 다시 보낼 말
        self.window = CharacterWindow()
        self.bridge = ApprovalBridge()
        self.store = KeyStore()
        self.appearance = AppearanceStore()
        self.scanner = SecurityScanner(own_paths=own_paths())   # 보안 감시 (설정 창 '보안' 탭에서 켜야 동작)
        self.scan_loop = ScanLoop(self.scanner)
        self.defender = DefenderStatusCache()     # Defender 실시간 보호 상태 (배경에서 30분마다)
        self.settings_dialog: SettingsDialog | None = None

        # ── API 키 ──
        key, source = resolve_api_key(self.store)

        # ── 로직코어 준비 ──
        self.settings = Settings.load()
        apply_theme(self.app, self.window, self.settings.general.theme)   # 레트로/클래식 (desktop/theme.py)
        self.usage = UsageTracker()
        # ── 목소리: 말소리('웅나나!')를 소리로 (만든 소리는 data/tts_cache에 보관) ──
        self.synth = Synthesizer(log=log.info)
        self.voice = VoicePlayer(self.synth, self)
        self.voice.set_volume(self.settings.tts.volume)
        # 말소리 미리 만들기: 설정을 바꾸는 중(슬라이더 등)에는 기다렸다가 멈춘 뒤 한 번만
        self._warm_timer = QTimer(self)
        self._warm_timer.setSingleShot(True)
        self._warm_timer.timeout.connect(self._warm_voice)
        self._warm_timer.start(20_000)                 # 켜고 조금 뒤 (첫 인사·키 확인과 겹치지 않게)
        # ── 대답이 너무 늦으면 원인 기록 ──
        self._busy_since = time.monotonic()
        self._stack_dumped = False
        self._busy_timer = QTimer(self)
        self._busy_timer.timeout.connect(self._watch_busy)
        self._busy_timer.start(10_000)
        # ── 음성 명령: "방부야, ~해줘" (켜져 있을 때만 마이크를 씀) ──
        self.mic: MicListener | None = None
        self.listen_status = "꺼져 있어요"
        self.wake = WakeController(self._wake_words, lambda: self.settings.listen.follow_up)
        self.voice.player.playbackStateChanged.connect(self._on_voice_state)
        QTimer.singleShot(3_000, self._apply_listen)
        self.reminders = ReminderStore()                                     # 일정·알림 (data/reminders.json)
        tools = build_tools(self.settings, writer=llm_writer(lambda: self.core.llm), reminders=self.reminders)
        self.core_tools = tools                    # 나중에 도구를 바꿔 끼울 때 (화면 설명 권한 등)
        tools.register(make_usage_tool(self.usage, lambda: self.settings.general.budget_usd))
        tools.register(self._open_settings_tool())
        register_security_tools(tools, self.scanner, self.defender)
        # ── 문서 검색 (RAG): 방부 자신의 data 폴더(기억·보안 기록)는 절대 색인하지 않음 ──
        self.doc_index = DocumentIndex()
        self.semantic = SemanticIndex()                     # 의미 검색 벡터 (data/rag/vectors.*)
        self.indexer = RagIndexer(self.doc_index, lambda: self.settings.rag, exclude=[Path("data")],
                                  semantic=self.semantic)
        register_rag_tools(tools, self.doc_index, lambda: self.settings.rag, self.semantic)
        # 화면 설명: 주인이 보던 창을 기억해 두고, 찍을 때 방부 창은 잠깐 투명하게
        self.foreground = ForegroundTracker(self)
        self.hider = OwnWindowHider(self)
        self._register_screen_tool()
        # 클립보드·웹 페이지: 복사한 글 요약·번역·다듬기, 링크·지금 보는 페이지 요약
        self.clipboard = ClipboardBridge(GuiCaller(self))
        for tool in make_clipboard_tools(self.clipboard.read, self.clipboard.write, encode_image):
            tools.register(tool)
        self._register_web_read_tools()
        # 집중 모드 (뽀모도로): 집중하는 동안 방해 금지, 끝나면 알림
        self.focus = FocusTimer()
        # 놀아주기·간식 (포인트·기록은 data/play.json)
        self.play = PlayBook()
        self.play_window: PlayWindow | None = None
        self._focus_key = None
        tools.register(make_focus_tool(self.focus, on_start=self._dnd_now, on_change=self.focus_changed.emit))
        self.focus_changed.connect(self._sync_focus)
        # MCP 서버: 다른 프로그램의 도구 (연결은 켜고 조금 뒤 배경에서)
        self.mcp = McpManager(lambda: self.settings.mcp, tools, SecretStore(),
                              on_change=self.mcp_status_changed.emit, on_problem=self.mcp_problem.emit)
        self.mcp_problem.connect(self._on_mcp_problem)
        self.mcp_status_changed.connect(self._on_mcp_status)
        # 막혔을 때 연결 제안: Claude가 "GitHub가 필요해요"를 알리면 대답 뒤 연결 창을 권함
        tools.register(make_suggest_connection_tool(self.connection_offer.emit, self._configured_server_name,
                                                    self._allowed_folders))
        self.connection_offer.connect(self._on_connection_offer)
        if self.settings.mcp.servers:
            QTimer.singleShot(5_000, self.mcp.sync_in_background)
        if self.settings.rag.enabled:
            self.indexer.start()
        # 검색 사이트 제한: "잡코리아, 사람인에서 찾아줘" → 확인 창 → 이번 대답만 그 사이트로
        self.search_scope = SearchScope()
        tools.register(make_limit_sites_tool(self.search_scope, self.bridge.confirm_sites,
                                             lambda: self.settings.general.web_search))
        self.core = LogicCore(
            self._make_llm(key), tools=tools,
            approver=self.bridge.approve, batch_approver=self.bridge.approve_many, notifier=self.bridge.notify,
            profile=self.settings.character,
        )
        self.core.search_scope = self.search_scope

        # ── 기억 관리: 설정 창 '기억' 탭, "그거 잊어줘" ──
        self.memory_editor = MemoryEditor(lambda: self.core.memory, self.core.data_dir / "memory")
        tools.register(make_forget_tool(self.memory_editor, on_change=self.memory_changed.emit))
        tools.register(make_search_memory_tool(self.memory_editor))
        self.memory_changed.connect(self._refresh_memory_tab)

        # ── LLM 호출은 별도 스레드에서 ──
        self.worker_thread = QThread()
        self.worker = TalkWorker(self.core)
        self.worker.moveToThread(self.worker_thread)
        self.window.message_sent.connect(self._on_message)
        self.window.files_dropped.connect(self._on_files_dropped)
        self.window.attachments_cleared.connect(self._clear_attachments)
        self._refresh_commands()                 # '/'를 치면 뜨는 명령어 목록
        self.talk_requested.connect(self.worker.run)   # 스레드가 달라서 자동으로 큐 연결
        self.worker.finished.connect(self._on_reply)
        self.worker.failed.connect(self._on_error)
        self.worker.attached.connect(self._on_attached)
        self.worker.attach_failed.connect(self._on_attach_failed)
        self.worker_thread.start()

        self.bridge.ask.connect(self._ask_approval)
        self.bridge.ask_sites.connect(self._ask_sites)
        self.bridge.ask_many.connect(self._ask_batch_approval)
        self.bridge.notice.connect(self._notice)
        self.settings_requested.connect(self.open_settings)

        # ── 트레이 ──
        self.tray = QSystemTrayIcon(self._tray_icon(), self.app)
        self.tray.setToolTip(f"{self.core.profile.name} (v{__version__})")
        self.tray_menu = self.window.build_menu(self._menu_actions())
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

        self.window.menu_requested.connect(lambda pos: self.window.build_menu(self._menu_actions()).exec(pos))

        # ── 능동 트리거: 1분마다 '먼저 말할 것'이 있는지 확인 ──
        self.weather_line = WeatherLine(lambda: get_weather({}, self.settings))   # 배경에서 오늘 날씨 준비
        self.weather_line.get()
        self.daily = DailyBriefingTrigger(self._current_state, self.weather_line.get)
        self.notices = NoticeManager([
            KeyExpiryTrigger(self.store.info),
            self.daily,                                            # 하루 첫 인사 + 날씨
            AnniversaryTrigger(self._facts, self._episodes),       # 기억 속 날짜 있는 일 (생일·모임·여행…)
            LonelyTrigger(self._current_state),                    # 오래 말을 안 걸면 (삐지면 삐진 말투로)
            LowEnergyTrigger(self._current_state),                 # 배터리 부족
            BreakReminderTrigger(self._current_state, idle_seconds),   # 2시간 넘게 쉬지 않으면
            SecurityTrigger(self.scanner),                         # 새 의심 파일·자동 실행 등록
            DefenderTrigger(self.defender, lambda: self.scanner.state.enabled),   # 실시간 보호 꺼짐
            CleanupReportTrigger(lambda: self.settings.cleanup),   # 자동 청소 결과
            BudgetTrigger(self.usage, lambda: self.settings.general.budget_usd,
                          lambda: self.settings.general.stop_over_budget),   # 월 예산 50·80·100%
            UpdateTrigger(UpdateChecker(), lambda: self.settings.general.check_updates),   # 새 버전
        ], policy=self.settings.general.notice_policy())
        if self.scanner.state.enabled:
            self.scan_loop.start()
        self.tray.setContextMenu(self.window.build_menu(self._menu_actions()))   # 방해 금지 상태 반영
        self.notice_timer = QTimer(self)
        self.notice_timer.timeout.connect(self._check_notices)
        self.notice_timer.start(60_000)
        QTimer.singleShot(8_000, self._check_notices)   # 첫 인사가 끝난 뒤 한 번

        # ── 일정·알림: 주인이 부탁한 알림이라 15초마다 확인하고, 조용한 시간·방해 금지·게임 중에도 울림 ──
        self.reminder_timer = QTimer(self)
        self.reminder_timer.timeout.connect(self._check_reminders)
        self.reminder_timer.start(15_000)
        QTimer.singleShot(10_000, self._check_reminders)   # 꺼져 있던 동안 놓친 알림 (첫 인사 뒤)
        # ── 집중 모드: 1초마다 남은 시간 표시, 단계가 끝나면 알림 ──
        self.focus_timer = QTimer(self)
        self.focus_timer.timeout.connect(self._tick_focus)
        self.focus_timer.start(1_000)
        self._sync_focus()                                  # 껐다 켰을 때 이어지는 집중 모드

        # ── 임시 파일 자동 정리: 1시간마다 '할 때가 됐는지' 확인 (설정에서 켰을 때만) ──
        self.cleaner = AutoCleaner(lambda: self.settings.cleanup, self._save_cleanup)
        self.cleanup_timer = QTimer(self)
        self.cleanup_timer.timeout.connect(self._maybe_cleanup)
        self.cleanup_timer.start(60 * 60_000)
        QTimer.singleShot(5 * 60_000, self._maybe_cleanup)   # 켜고 5분 뒤 한 번

        # ── 전역 단축키 (설정에서 켰을 때만) ──
        self.hotkeys = HotkeyController(self)
        self.hotkeys.triggered.connect(self._on_hotkey)
        QTimer.singleShot(2_000, self._apply_hotkeys)

        # ── 첫 인사 ──
        self.window.set_emotion(self.core.state.emotion())
        self.window.show()
        if source == "none":
            self._say("저를 깨우려면 API 키가 필요해요. 설정 창에서 등록해 주세요!", "confused")
            self.open_settings(TAB_API, first_run=True)
        else:
            # 오랜만인지, 삐졌는지, 지쳤는지에 따라 인사가 달라짐
            now = datetime.now()
            text, emotion = greeting_text(self.core.state, now)
            reason = greeting_reason(self.core.state, now) or "프로그램을 켜서 인사함"
            if source == "env":
                text += " (지금은 .env의 키를 쓰고 있어요. 'API 키 바꿔줘'라고 하면 더 안전하게 등록할 수 있어요.)"
            self._say(text, emotion, remark=reason)
            self.daily.greeted_on = date.today()   # 오늘 브리핑에서는 날씨만
        # 방부를 켠 것도 만난 것 → 켜자마자 '오래 안 왔네' 알림이 뜨지 않게
        self.core.state.last_interaction = datetime.now()

    # ── LLM / 키 ──────────────────────────────────────────
    def _make_llm(self, key: str | None):
        if not key:
            return MissingKeyLLM()
        g = self.settings.general
        return AnthropicLLM(api_key=key, model=g.model_chat or None, doc_model=g.model_docs or None,
                            on_usage=self.usage.record,   # 호출마다 사용량을 쌓음 (예산 알림용)
                            web_search=lambda: self.settings.general.web_search,   # 설정을 바꾸면 다음 대답부터
                            search_domains=lambda: self.search_scope.domains,      # 주인이 정한 사이트로만
                            on_domains_blocked=self.search_scope.mark_unreachable)  # AI 검색을 막은 사이트는 빼고

    @Slot()
    def _register_screen_tool(self) -> None:
        if sys.platform != "win32":
            return
        self.core_tools.replace("look_at_screen", make_screen_tool(
            self.foreground.last_window, lambda: ScreenSettings(self.settings.general.screen_permission),
            hide_own_windows=self.hider.run_hidden))

    def _register_web_read_tools(self) -> None:
        self.core_tools.replace("read_web_page", make_read_page_tool(
            lambda: WebSettings.from_value(self.settings.general.web_permission)))
        if sys.platform == "win32":
            self.core_tools.replace("read_current_page", make_current_page_tool(
                self.foreground.last_window, self.clipboard.ops()))

    def _on_general_changed(self) -> None:
        if self.settings.general.theme != theme.current().id:     # 화면 테마가 바뀜
            apply_theme(self.app, self.window, self.settings.general.theme)
            if self.settings_dialog is not None:     # 열려 있는 설정창도 HUD ↔ 탭 모양 전환
                self.settings_dialog.refresh_theme()
            if self.play_window is not None:
                self.play_window.refresh_theme()
        self._register_screen_tool()          # 화면 보여 주기 권한이 바뀌었을 수 있음
        self._register_web_read_tools()       # 웹 페이지 읽기 권한도
        g = self.settings.general
        if isinstance(self.core.llm, AnthropicLLM):   # 재시작 없이 다음 대화부터 새 모델
            self.core.llm.model = g.model_chat or os.getenv("BANGBOO_MODEL") or DEFAULT_MODEL
            self.core.llm.doc_model = g.model_docs or self.core.llm.model
        self.notices.policy = g.notice_policy()
        self._refresh_commands()              # 개발자 모드를 켜고 끄면 '/' 목록도
        log.info("일반 설정 변경: 대화 모델 %s, 예산 %.2f", g.model_chat or "(기본)", g.budget_usd)

    @Slot(object)
    def _on_key_changed(self, key) -> None:
        # 진행 중인 대화는 예전 키로 끝나고, 다음 대화부터 새 키를 씀
        self.core.llm = self._make_llm(key)
        if key:
            self._say("새 키로 다시 깨어났어요! 이제 이야기할 수 있어요.", "happy")
        else:
            self._say("키가 삭제됐어요. 새 키를 넣어 주기 전까지는 대답할 수 없어요.", "sad")

    def _open_settings_tool(self) -> Tool:
        """'키 바꾸고 싶어'처럼 미리 정한 표현에 없는 말은 LLM이 이 도구로 설정 창을 연다."""
        tabs = [TAB_GENERAL, TAB_API, TAB_CHARACTER, TAB_VOICE, TAB_LISTEN, TAB_APPEARANCE, TAB_APPS, TAB_WEB,
                TAB_SECURITY, TAB_CLEANUP, TAB_RAG, TAB_MCP, TAB_MEMORY, TAB_HOTKEY]

        def run(args: dict) -> str:
            tab = args.get("tab") if args.get("tab") in tabs else ""
            self.settings_requested.emit(tab)   # 작업자 스레드 → UI 스레드
            return f"설정 창을 열었어요{f' ({tab} 탭)' if tab else ''}."
        return Tool(
            name="open_settings",
            description=(
                "설정 창을 연다. 주인이 설정·옵션을 원하거나, API 키를 바꾸고 싶어 하거나(API 키 탭), "
                "이름·성격·말소리를 바꾸고 싶어 하거나(캐릭터 탭), 그림·외형을 바꾸고 싶어 하거나(외형 탭), "
                "실행할 앱을 등록·수정하고 싶어 하거나(앱 탭), "
                "즐겨찾기 사이트·브라우저·문서 폴더를 바꾸고 싶어 하거나(웹·문서 탭), "
                "보안 감시를 켜거나 감시 폴더·격리 파일을 관리하고 싶어 하거나(보안 탭), "
                "자동 청소를 설정하고 싶어 하거나(청소 탭), 문서 검색 폴더를 등록하고 싶어 하거나(문서 검색 탭), "
                "모델·예산·알림 규칙·자동 실행을 바꾸고 싶어 하거나(일반 탭), "
                "방부가 기억하는 것을 보거나 고치고 싶어 하거나(기억 탭), 전역 단축키를 켜거나 바꾸고 싶어 할 때(단축키 탭) 쓴다."
            ),
            input_schema={
                "type": "object",
                "properties": {"tab": {"type": "string", "enum": tabs, "description": "열 탭 (모르면 비움)"}},
            },
            func=run,
            permission="free",
        )

    # ── 설정 창 ───────────────────────────────────────────
    @Slot(str)
    def open_settings(self, tab: str | None = None, first_run: bool = False) -> None:
        if self.settings_dialog is None:
            self.settings_dialog = SettingsDialog(self.store, self.settings, self.appearance, self.scanner,
                                                  first_run=first_run, defender=self.defender,
                                                  index=self.doc_index, indexer_running=lambda: self.indexer.running,
                                                  semantic=self.semantic, mcp=self.mcp, memory=self.memory_editor,
                                                  usage=self.usage, list_voices=WindowsEngine().voices,
                                                  list_edge_voices=EdgeEngine().voices,
                                                  mic_level=lambda: self.mic.level if self.mic and self.mic.running else 0.0)
            self.settings_dialog.listen_changed.connect(self._on_listen_changed)
            self.settings_dialog.hotkeys_changed.connect(self._apply_hotkeys)
            self.settings_dialog.hotkeys_editing.connect(self._on_hotkeys_editing)
            self.settings_dialog.mcp_changed.connect(self.mcp.sync_in_background)
            self.settings_dialog.mcp_reconnect_requested.connect(self._reconnect_mcp)
            if self.settings_dialog.mcp_tab is not None:
                self.settings_dialog.mcp_tab.easy_connect_requested.connect(self.open_connection_wizard)
            if self.settings_dialog.listen_tab is not None:
                self.settings_dialog.listen_tab.set_status(self.listen_status)
            self.settings_dialog.tts_changed.connect(self._on_tts_changed)
            self.settings_dialog.voice_preview_requested.connect(self._preview_voice)
            self.settings_dialog.voice_cache_clear_requested.connect(self._clear_voice_cache)
            if self.settings_dialog.voice_tab is not None:
                self.voice.finished.connect(self.settings_dialog.voice_tab.show_result)
            self.settings_dialog.rag_changed.connect(self._on_rag_changed)
            self.settings_dialog.general_changed.connect(self._on_general_changed)
            self.settings_dialog.reindex_requested.connect(self.indexer.reindex_now)
            self.settings_dialog.key_changed.connect(self._on_key_changed)
            self.settings_dialog.profile_changed.connect(self._on_profile_changed)
            self.settings_dialog.appearance_changed.connect(self._on_appearance_changed)
            self.settings_dialog.apps_changed.connect(self._on_apps_changed)
            self.settings_dialog.web_changed.connect(self._on_web_changed)
            self.settings_dialog.security_changed.connect(self._on_security_changed)
            self.settings_dialog.security_scan_requested.connect(self.scan_loop.scan_now)
        self.settings_dialog.open_tab(tab if isinstance(tab, str) else None)   # 메뉴에서 오면 bool이 들어옴
        self._show_hotkey_status()

    @Slot(object)
    def _on_profile_changed(self, profile: CharacterProfile) -> None:
        self.core.profile = profile   # 다음 대화부터 새 이름·성격·말소리
        self._warm_timer.start(3_000)  # 말소리가 바뀌었으면 새 소리를 미리 만듦
        self.tray.setToolTip(profile.name)
        self._say(f"이제 '{profile.name}'(으)로 이렇게 말할게요!", "happy")

    @Slot()
    def _on_apps_changed(self) -> None:
        # 앱 실행 도구를 새 목록으로 다시 만든다 (앱이 하나도 없으면 도구를 뺌)
        self.core.tools.replace("launch_app", make_launch_tool(self.settings.apps))
        refresh_web_tools(self.core.tools, self.settings, llm_writer(lambda: self.core.llm))   # 브라우저 경로도 앱 목록을 씀
        self._say("앱 목록을 새로 외웠어요!", "happy")

    @Slot(bool)
    def _on_rag_changed(self, on: bool) -> None:
        if on:
            self.indexer.start()
            self.indexer.reindex_now()
        else:
            self.indexer.stop()

    @Slot(bool)
    def _on_security_changed(self, on: bool) -> None:
        if on:
            self.scan_loop.start()
            self._say("보안 감시를 시작했어요! 지금 있는 파일은 기억만 해 두고, 새로 생기는 것만 살펴볼게요.", "happy")
        else:
            self.scan_loop.stop()
            self._say("보안 감시를 껐어요.", "neutral")

    @Slot()
    def _on_web_changed(self) -> None:
        refresh_web_tools(self.core.tools, self.settings, llm_writer(lambda: self.core.llm))
        self._say("웹·문서 설정을 새로 외웠어요!", "happy")

    @Slot()
    def _on_appearance_changed(self) -> None:
        self.window.reload_appearance()
        self.tray.setIcon(self._tray_icon())
        self._say("새 모습 어때요?", "happy")

    # ── 말하기 ────────────────────────────────────────────
    def _say(self, subtitle: str, emotion: str, alarm: bool = False, remark: str | None = None) -> None:
        """지금 캐릭터의 말소리로 말풍선을 띄운다 (웅나, 냐옹, 또는 말소리 없이). 목소리를 켰으면 소리도.

        remark: 먼저 건넨 말(인사·알림)일 때 그 이유. 주면 다음 대화 때 Claude가 이 말을 알고 이어서 답한다.
        """
        self.chatlog.add("bangboo", subtitle)
        if remark is not None:
            self.core.note_remark(subtitle, remark)
        pack = self.core.profile.voice_pack()
        speech = make_speech(subtitle, emotion, pack)
        self.window.say(speech, subtitle, emotion)
        self._speak(speech, alarm)

    def _speak(self, speech: str, alarm: bool = False) -> None:
        """말풍선에 띄운 말소리를 목소리로 (켜져 있고, 지금 소리 내도 될 때만). 모든 말풍선이 여기를 거친다."""
        tts = self.settings.tts
        if not tts.enabled:
            return
        pack = self.core.profile.voice_pack()
        dnd = bool(getattr(self, "notices", None) and self.notices.do_not_disturb)
        fullscreen = tts.mute_fullscreen and not alarm and is_fullscreen_app_active()
        if should_speak(tts, fullscreen=fullscreen, dnd=dnd, alarm=alarm):
            self.voice.speak(make_request(speech, pack.id, tts), late_ok=alarm)
        else:
            self.voice.stop()

    # ── 목소리 설정 ───────────────────────────────────────
    # ── MCP ──────────────────────────────────────────────
    @Slot()
    def _on_mcp_status(self) -> None:
        if self.settings_dialog and self.settings_dialog.mcp_tab:
            self.settings_dialog.mcp_tab.refresh()
        self._check_resume()

    # ── 막혔을 때 연결 (쉬운 MCP 연결) ──────────────────────
    def _configured_server_name(self, preset_id: str) -> str | None:
        preset = find_preset(preset_id)
        cfg = configured_preset(preset, self.settings.mcp.servers) if preset else None
        return cfg.name if cfg else None

    def _allowed_folders(self) -> list[str]:
        preset = find_preset("folder")
        cfg = configured_preset(preset, self.settings.mcp.servers) if preset else None
        return config_folders(cfg) if cfg else []

    @Slot(str, str, bool)
    def _on_connection_offer(self, preset_id: str, reason: str, resume: bool) -> None:
        if self._pending_offer and self._pending_offer[0] in (preset_id, TOKEN_OFFER):
            return      # 도구 오류에서 먼저 알아챈 제안(시도한 경로·서버 이름이 들어 있음)을 그대로 둠
        self._pending_offer = (preset_id, self._last_request if resume else "", "", "")

    @Slot(str, str, str)
    def _on_mcp_problem(self, server: str, kind: str, detail: str) -> None:
        """MCP 도구가 '토큰이 틀렸다'·'허용 안 된 폴더'라고 실패: Claude가 제안 도구를 안 불러도 대답 뒤에 물어봄."""
        if kind == "auth":
            self._pending_offer = (TOKEN_OFFER, self._last_request, "", server)
        elif kind == "folder":
            self._pending_offer = ("folder", self._last_request, detail, server)

    def _ask_connection(self, preset_id: str, request: str, wanted: str = "", server: str = "") -> None:
        if preset_id == TOKEN_OFFER:
            self._ask_new_token(server, request)
            return
        preset = find_preset(preset_id)
        if preset is None:
            return
        existing = next((s for s in self.settings.mcp.servers if s.name == server), None) if server else None
        existing = existing or configured_preset(preset, self.settings.mcp.servers)
        if existing is not None:
            if preset.id == "folder":
                self._ask_add_folder(existing, request, wanted)
            return
        box = QMessageBox(QMessageBox.Icon.Question, f"방부 · {preset.title} 연결",
                          f"{preset.title}에 연결하면 할 수 있어요.\n\n{preset.summary}\n\n"
                          f"지금 연결할까요? {ask_phrase(preset)}" +
                          ("\n연결되면 아까 부탁하신 것을 이어서 할게요." if request else ""), parent=self.window)
        go = box.addButton("연결하기", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is go:
            self.open_connection_wizard(preset_id, request)

    def _ask_add_folder(self, cfg, request: str, wanted: str = "") -> None:
        """폴더 연결은 있는데 그 폴더가 허용 목록에 없을 때: 폴더만 골라 더하고 다시 연결."""
        folders = config_folders(cfg)
        start = guess_folder(wanted, Path.home())
        in_docs = any(same_path(start, f) for f in self.settings.rag.folders) if wanted else False
        box = QMessageBox(QMessageBox.Icon.Question, "방부 · 폴더 더하기",
                          "지금은 이 폴더만 볼 수 있어요.\n\n" + "\n".join(f"· {f}" for f in folders) +
                          "\n\n다른 폴더도 볼 수 있게 더할까요? 폴더만 고르면 돼요." +
                          (f"\n\n'{start.name}' 폴더는 문서 검색에 등록돼 있지만, 문서 검색은 내용을 찾아 읽을 때만 써요. "
                           "파일 목록을 보거나 옮기고 정리하려면 여기에도 더해야 해요." if in_docs else "") +
                          ("\n더하면 아까 부탁하신 것을 이어서 할게요." if request else ""), parent=self.window)
        go = box.addButton("폴더 고르기", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("나중에", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(go)
        box.exec()
        if box.clickedButton() is not go:
            return
        folder = QFileDialog.getExistingDirectory(self.window, "방부가 더 볼 폴더 고르기", str(start))
        if not folder:
            return
        updated = add_config_folder(cfg, folder)
        if updated is None:
            self._say("그 폴더는 이미 볼 수 있어요.", "neutral")
            return
        servers = self.settings.mcp.servers
        previous = list(servers)
        self.settings.mcp.servers = [updated if s.name == cfg.name else s for s in servers]
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            self.settings.mcp.servers = previous
            self._say(f"폴더를 더하지 못했어요: {e}", "confused")
            return
        self.chatlog.add("tool", f"MCP '{cfg.name}'에 폴더 추가: {Path(folder)}")
        # 이어서 할 때 Claude가 지난 대화의 '허용 안 됨'만 보고 또 폴더를 더하자고 하지 않게
        self.core.note_remark(f"'{Path(folder)}' 폴더를 파일 연결의 허용 목록에 더했어요. 이제 이 폴더를 볼 수 있어요.",
                              "폴더 허용이 바뀜 — 지난 대화의 '허용되지 않음'은 이제 맞지 않음")
        self.mcp.status[cfg.name] = ServerStatus("연결 중")   # 다시 연결이 끝나기 전에 '연결됨'으로 오해하지 않게
        self._resume = (cfg.name, request)
        self._on_mcp_status()
        self.mcp.sync_in_background()
        self._say(f"'{Path(folder).name}' 폴더를 더하고 다시 연결하는 중이에요…", "neutral")
        QTimer.singleShot(150_000, lambda name=cfg.name: self._resume_timeout(name))

    def _ask_new_token(self, server: str, request: str) -> None:
        """토큰이 만료됐거나 틀림: 새 토큰만 받아 자격 증명 관리자에 넣고 그 서버만 다시 연결."""
        cfg = next((s for s in self.settings.mcp.servers if s.name == server), None)
        if cfg is None:
            return
        preset = preset_for_config(cfg)
        key = preset.secret.key if preset and preset.secret else (cfg.env_keys[0] if cfg.env_keys else "")
        if not key:
            self._say(f"'{server}' 연결이 인증에 실패했어요. 설정 'MCP' 탭에서 확인해 주세요.", "confused")
            return
        secret = preset.secret if preset and preset.secret and preset.secret.key == key else None
        title = preset.title if preset else server
        try:
            dlg = TokenDialog(self.window, title, secret.label if secret else key,
                              secret.hint if secret else "", secret.help_url if secret else "", resume=bool(request))
            if not dlg.exec() or not dlg.token:
                return
            self.mcp.secrets.set(cfg.name, key, dlg.token)
        except Exception as e:      # 창 오류·keyring 문제도 조용히 끝나지 않게
            log.exception("토큰 바꾸기 실패")
            self._say(f"토큰을 바꾸지 못했어요 ({type(e).__name__}). 설정 'MCP' 탭에서 확인해 주세요.", "confused")
            return
        self.chatlog.add("tool", f"MCP '{cfg.name}' 토큰 바꿈")
        self.core.note_remark(f"{title} 토큰을 새로 넣었어요. 이제 다시 쓸 수 있어요.",
                              "토큰이 바뀜 — 지난 대화의 '토큰 만료'는 이제 맞지 않음")
        self.mcp.status[cfg.name] = ServerStatus("연결 중")   # 예전 '연결됨'을 보고 바로 이어서 하지 않게
        self._resume = (cfg.name, request)
        self._on_mcp_status()

        def reconnect(name=cfg.name):
            try:
                self.mcp.disconnect(name, state="연결 중")    # 예전 토큰으로 켜진 서버를 끄고
                self.mcp.sync()                              # 새 토큰으로 다시
            except Exception:
                log.exception("MCP 다시 연결 실패")
        threading.Thread(target=reconnect, name="bangboo-mcp-token", daemon=True).start()
        self._say(f"새 토큰으로 {title}에 다시 연결하는 중이에요…", "neutral")
        QTimer.singleShot(150_000, lambda name=cfg.name: self._resume_timeout(name))

    @Slot(str)
    def open_connection_wizard(self, preset_id: str, resume_text: str = "") -> None:
        preset = find_preset(preset_id)
        if preset is None:
            return
        existing = configured_preset(preset, self.settings.mcp.servers)
        if existing is not None:
            if preset.id == "folder":           # 폴더는 하나 더 허용할 수 있음
                self._ask_add_folder(existing, resume_text)
            else:
                self._say(f"{preset.title}은(는) 이미 '{existing.name}'(으)로 연결해 뒀어요.", "neutral")
            return
        parent = self.settings_dialog if self.settings_dialog and self.settings_dialog.isVisible() else None
        try:
            dlg = ConnectWizard(parent, preset, self.mcp.secrets, {s.name for s in self.settings.mcp.servers})
            accepted = dlg.exec()
        except Exception as e:      # 창을 못 열면 조용히 끝나지 않게 (버튼을 눌렀는데 아무 일도 없는 것처럼 보임)
            log.exception("연결 창 열기 실패")
            self._say(f"{preset.title} 연결 창을 열지 못했어요 ({type(e).__name__}). "
                      "설정 'MCP' 탭의 '직접 추가'로 연결할 수 있어요.", "confused")
            return
        if not accepted or dlg.result_cfg is None:
            return
        cfg = dlg.result_cfg
        previous = list(self.settings.mcp.servers)
        self.settings.mcp.servers.append(cfg)
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            self.settings.mcp.servers = previous
            self._say(f"연결 설정을 저장하지 못했어요: {e}", "confused")
            return
        self.chatlog.add("tool", f"MCP 연결 추가: {cfg.name} ({preset.title})")
        self.core.note_remark(f"{preset.title} 연결을 추가했어요. 이제 그 도구를 쓸 수 있어요.",
                              "연결이 바뀜 — 지난 대화의 '연결이 없음'은 이제 맞지 않음")
        self._resume = (cfg.name, resume_text)
        self._on_mcp_status()                   # 설정 탭 목록 새로고침
        self.mcp.sync_in_background()
        self._say(f"{preset.title}에 연결하는 중이에요… 처음엔 필요한 걸 내려받느라 1분쯤 걸릴 수 있어요.", "neutral")
        QTimer.singleShot(150_000, lambda name=cfg.name: self._resume_timeout(name))

    def _check_resume(self) -> None:
        if not self._resume:
            return
        name, text = self._resume
        st = self.mcp.status.get(name)
        if st is None or st.state not in ("연결됨", "오류"):
            return
        self._resume = None
        if st.state == "오류":
            self._say(f"연결하지 못했어요: {st.error[:200]}\n설정 'MCP' 탭에서 확인해 주세요.", "confused")
            return
        tools = len(st.tools)
        if text:
            self._say(f"연결됐어요! 도구 {tools}개가 생겼어요. 아까 부탁하신 것 이어서 할게요.", "happy")
            QTimer.singleShot(1500, lambda: self._resume_request(text))
        else:
            self._say(f"연결됐어요! 도구 {tools}개가 생겼어요. 이제 부탁해 보세요.", "happy")

    def _resume_request(self, text: str, tries: int = 0) -> None:
        if self.window.busy and tries < 20:       # 다른 대답 중이면 잠깐 기다림
            QTimer.singleShot(2000, lambda: self._resume_request(text, tries + 1))
            return
        if not self.window.busy:
            self._on_message(text)

    def _resume_timeout(self, name: str) -> None:
        if self._resume and self._resume[0] == name:
            self._resume = None
            self._say("연결이 오래 걸리고 있어요. 설정 'MCP' 탭에서 상태를 확인해 주세요.", "confused")

    def _reconnect_mcp(self) -> None:
        """'다시 연결': 모두 끊고 설정대로 다시 (토큰을 바꿨을 때 등)."""
        def run():
            self.mcp.stop_all()
            self.mcp.sync()
        threading.Thread(target=run, name="bangboo-mcp-reconnect", daemon=True).start()

    # ── 음성 명령 ─────────────────────────────────────────
    def _wake_words(self) -> list[str]:
        return self.settings.listen.effective_wake_words(self.core.profile.name)

    def _apply_listen(self) -> None:
        """설정에 맞춰 마이크를 켜고 끈다. 모델이 바뀌었으면 새로 준비."""
        li = self.settings.listen
        if self.mic is not None and (not li.enabled or self.mic.transcriber.model_name != li.model):
            self.mic.stop()
            if self.mic.transcriber.model_name != li.model:
                self.mic.deleteLater()
                self.mic = None
        if not li.enabled:
            self.wake.cancel()
            self._on_listen_status("꺼져 있어요")
            return
        if self.mic is None:
            self.mic = MicListener(
                WhisperTranscriber(li.model),
                hint=lambda: prompt_hint(self._wake_words()),
                gate=lambda: not (self.settings.listen.pause_fullscreen and is_fullscreen_app_active()),
                sensitivity=li.sensitivity, parent=self,
            )
            self.mic.heard.connect(self._on_heard)
            self.mic.status.connect(self._on_listen_status)
            self.mic.failed.connect(self._on_listen_failed)
            self.mic.activity.connect(self._on_listen_activity)
        self.mic.set_sensitivity(li.sensitivity)
        self.mic.request_start()

    @Slot(str)
    def _on_listen_status(self, text: str) -> None:
        self.listen_status = text
        if self.settings_dialog and self.settings_dialog.listen_tab:
            self.settings_dialog.listen_tab.set_status(text)

    @Slot(str)
    def _on_listen_activity(self, text: str) -> None:
        if self.settings_dialog and self.settings_dialog.listen_tab:
            self.settings_dialog.listen_tab.set_heard(text)

    @Slot(str)
    def _on_listen_failed(self, message: str) -> None:
        log.warning("음성 명령 멈춤: %s", message)
        self._on_listen_status(f"⚠ {message}")
        self.window.show_notice(f"🎤 {message}")

    @Slot(object)
    def _on_voice_state(self, state) -> None:
        """방부가 말하는 동안엔 듣지 않음 (자기 목소리를 명령으로 착각하지 않게)."""
        if self.mic is None:
            return
        from PySide6.QtMultimedia import QMediaPlayer
        if state == QMediaPlayer.PlaybackState.PlayingState:
            self.mic.mute_for(15)
        else:
            self.mic.muted_until = time.monotonic() + 0.4

    @Slot(str)
    def _on_heard(self, text: str) -> None:
        heard = self.wake.handle(text, time.monotonic())
        if self.settings_dialog and self.settings_dialog.listen_tab:
            tag = {"wake": "→ 불렀어요!", "command": "→ 명령으로 알아들음"}.get(heard.kind if heard else "", "→ 이름으로 시작하지 않아서 무시")
            self.settings_dialog.listen_tab.set_heard(f"\"{text}\"  {tag}")
        if heard is None:
            return
        log.info("음성 명령: %s", "부름" if heard.kind == "wake" else "명령")   # 내용은 남기지 않음
        self.window.show()
        self.window.raise_()
        if heard.kind == "wake":
            self._say("네, 말씀하세요!", "happy")
            return
        if self.window.busy:
            self._notice("아직 앞의 말을 생각하고 있어요. 조금 뒤에 다시 불러 주세요.")
            return
        self.window.show_notice(f"🎤 \"{heard.text}\"")
        self._on_message(heard.text)

    def _toggle_listen(self) -> None:
        li = self.settings.listen
        li.enabled = not li.enabled
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            li.enabled = not li.enabled
            self._notice(str(e))
            return
        self._on_listen_changed()
        if self.settings_dialog and self.settings_dialog.listen_tab:
            self.settings_dialog.listen_tab._fill()
        name = self._wake_words()[0]
        self._say(f"이제 '{name}야'라고 부르면 들을게요!" if li.enabled else "음성 명령을 껐어요. 마이크를 쓰지 않아요.", "happy")

    @Slot()
    def _on_listen_changed(self) -> None:
        self._apply_listen()
        self.tray.setContextMenu(self.window.build_menu(self._menu_actions()))
        log.info("음성 명령 설정 변경: %s, %s", "켜짐" if self.settings.listen.enabled else "꺼짐", self.settings.listen.model)

    def _warm_voice(self) -> None:
        """'짧게' 모드에서 나올 말소리(20~30개)를 배경에서 미리 만들어 둔다 → 처음부터 바로 들림.
        설정이 또 바뀌면 이전 미리 만들기는 멈춘다."""
        tts = self.settings.tts
        self._warm_gen = getattr(self, "_warm_gen", 0) + 1
        if not tts.enabled or tts.length != "short":
            return
        pack = self.core.profile.voice_pack()
        reqs = [r for r in (make_request(t, pack.id, tts) for t in warmup_texts(pack)) if r is not None]
        gen = self._warm_gen

        def run() -> None:
            made = self.synth.warm(reqs, cancelled=lambda: gen != self._warm_gen)
            if made:
                log.info("말소리 %d개를 미리 만들어 둠", made)
        threading.Thread(target=run, name="bangboo-tts-warm", daemon=True).start()

    @Slot()
    def _on_tts_changed(self) -> None:
        tts = self.settings.tts
        self.voice.set_volume(tts.volume)
        self._warm_gen = getattr(self, "_warm_gen", 0) + 1   # 하던 미리 만들기는 멈추고
        self._warm_timer.start(3_000)                         # 3초 동안 더 안 바뀌면 새로 시작
        if not tts.enabled:
            self.voice.stop()
        self.tray.setContextMenu(self.window.build_menu(self._menu_actions()))
        log.info("목소리 설정 변경: %s, %s", "켜짐" if tts.enabled else "꺼짐", tts.engine)

    @Slot()
    def _preview_voice(self) -> None:
        """설정 창 '미리 듣기': 켜져 있지 않아도, 전체 화면이어도 들려줌."""
        pack = self.core.profile.voice_pack()
        if pack.silent:
            if self.settings_dialog and self.settings_dialog.voice_tab:
                self.settings_dialog.voice_tab.show_result(False, "지금 캐릭터는 말소리가 없어요 ('캐릭터' 탭에서 말소리를 골라 주세요).")
            return
        subtitle = "안녕하세요! 이렇게 말할게요."
        speech = make_speech(subtitle, "happy", pack)
        self.window.say(speech, subtitle, "happy")
        self.voice.set_volume(max(self.settings.tts.volume, 10))
        self.voice.speak(make_request(speech, pack.id, self.settings.tts), late_ok=True)

    @Slot()
    def _clear_voice_cache(self) -> None:
        n = self.synth.clear()
        if self.settings_dialog and self.settings_dialog.voice_tab:
            self.settings_dialog.voice_tab.status.setText(f"저장된 소리 {n}개를 지웠어요.")

    def _toggle_voice(self) -> None:
        tts = self.settings.tts
        tts.enabled = not tts.enabled
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            tts.enabled = not tts.enabled
            self._notice(str(e))
            return
        self._on_tts_changed()
        if self.settings_dialog and self.settings_dialog.voice_tab:
            self.settings_dialog.voice_tab._fill()
        self._say("목소리를 켰어요!" if tts.enabled else "목소리를 껐어요. 말풍선으로만 말할게요.", "happy")

    # ── 대화 ──────────────────────────────────────────────
    # ── 파일 끌어다 놓기 ──────────────────────────────────
    def _attachment_names(self) -> list[str]:
        return [Path(p).name for p in self.pending_files]

    def _refresh_attachments(self) -> None:
        names = self._attachment_names()
        self.window.set_attachments(names)
        if self.chatlog_window is not None:
            self.chatlog_window.set_attachments(names)

    @Slot(list)
    def _on_files_dropped(self, paths: list) -> None:
        folders, paths = split_folders([str(p) for p in paths])
        if folders:                   # 폴더는 첨부가 아니라 문서 검색에 등록할지 물어봄
            self._offer_folder_registration(folders)
        if not paths:
            return
        before = len(self.pending_files)
        self.pending_files, problems = accepted_paths(self.pending_files + paths)
        self._refresh_attachments()
        added = len(self.pending_files) - before
        for problem in problems:
            self.chatlog.add("notice", problem)
        if added > 0:
            self.window.open_input()
            text = (f"{attach_label(self._attachment_names())} 붙여 뒀어요. 무엇을 할까요?\n"
                    "(그냥 Enter면 요약 · 빈 칸에서 Backspace면 빼기)")
        else:
            text = "\n".join(problems) or "붙일 파일이 없어요."
        if problems and added > 0:
            text += "\n" + problems[0] + (f" 외 {len(problems) - 1}건" if len(problems) > 1 else "")
        self.window.show_notice(text)

    def _offer_folder_registration(self, folders: list[str]) -> None:
        """폴더를 놓으면: 문서 검색에 등록할지 묻고, 수락하면 등록·켜기·읽기 시작까지 한 번에."""
        merged, added, already = merge_folders(self.settings.rag.folders, folders)
        if not added:
            names = ", ".join(f"'{Path(f).name}'" for f in already)
            self.window.show_notice(f"{names}은(는) 이미 문서 검색에 들어 있어요. 그냥 '…에서 찾아줘'처럼 물어봐 주세요!")
            return
        listing = "\n".join(f"· {Path(f).name}   ({f})" for f in added)
        box = QMessageBox(QMessageBox.Icon.Question, "방부 · 문서 검색에 등록할까요?",
                          "폴더는 한 번 보고 마는 파일과 달리 설정의 '문서 검색'에 등록해서 써요.\n\n"
                          f"{listing}\n\n"
                          "등록하면 폴더 안 문서를 이 PC 안에서 색인해 두고, 질문하면 관련된 부분만 찾아 답해요.\n"
                          "(.env·키·인증서 파일과 .git·.venv·node_modules 폴더는 읽지 않아요)\n\n"
                          "이 폴더를 문서 검색에 등록할까요?", parent=self.window)
        register = box.addButton("등록하기", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(register)
        box.exec()
        if box.clickedButton() is not register:
            self.window.show_notice("등록하지 않았어요. 필요하면 설정 '문서 검색'에서 언제든 추가할 수 있어요.")
            return
        rag = self.settings.rag
        previous = (list(rag.folders), rag.enabled)
        rag.folders, rag.enabled = merged, True
        try:
            self.settings.save()
        except (ValueError, OSError) as e:
            rag.folders, rag.enabled = previous
            self._say(f"폴더를 등록하지 못했어요: {e}", "confused")
            return
        self._on_rag_changed(True)                       # 꺼져 있었어도 켜고, 바로 읽기 시작
        docs_tab = getattr(self.settings_dialog, "docs_tab", None) if self.settings_dialog else None
        if docs_tab is not None:
            docs_tab.refresh()
        self.chatlog.add("tool", "문서 검색에 폴더 등록: " + ", ".join(added))
        names = ", ".join(f"'{Path(f).name}'" for f in added)
        self._say(f"{names} 폴더를 문서 검색에 등록하고 읽기 시작했어요! "
                  "다 읽으면 '…에서 찾아줘'처럼 물어봐 주세요.", "happy")

    @Slot()
    def _clear_attachments(self) -> None:
        if self.pending_files:
            self.pending_files = []
            self._refresh_attachments()
            self.window.show_notice("붙인 파일을 뺐어요.")

    @Slot(str, list)
    def _on_attached(self, summary: str, problems: list) -> None:
        if summary:
            self.chatlog.add("tool", f"붙인 파일 보냄: {summary}")
        for problem in problems:
            self.chatlog.add("notice", problem)

    @Slot(str)
    def _on_attach_failed(self, message: str) -> None:
        self.window.set_busy(False)
        self.foreground.release()
        self._say(f"붙인 파일을 읽지 못해서 Claude에게 보내지 않았어요.\n{message}", "confused")

    @Slot(str)
    def _on_message(self, text: str) -> None:
        if self._quitting:
            return
        if not text.strip():
            if not self.pending_files:
                return
            text = DEFAULT_ATTACH_REQUEST                # 파일만 붙이고 빈 Enter → 요약
        self.chatlog.add("user", text)
        if is_command(text):
            text = command_catalog.canonical(text)       # '/방해금지' → '/dnd' (한국어 별칭)
            if command_catalog.is_dev_command(text) and not self.settings.general.dev_mode:
                self._notice(command_catalog.unknown_text(text, dev_mode=False))   # 시험용 명령은 개발자 모드에서만
                return
        if wants_quit(text):                            # "/quit", "종료해줘", "방부 꺼줘" → 인사하고 종료
            self.quit()
            return
        play_tab = wants_play(text)                     # "놀자", "간식 줄게", "/play" → 놀이 창 (LLM 없이)
        if play_tab:
            self.open_play(play_tab)
            return
        if wants_chat_log(text):                        # "/log", "대화 기록 보여줘"
            self.open_chat_log()
            return
        # "설정창 켜줘", "/option" 등: LLM 없이 바로 처리 (키가 잘못됐을 때도 열려야 함)
        want_voice = voice_toggle(text)                 # "목소리 켜줘", "소리 꺼줘"
        if want_voice is not None:
            if want_voice != self.settings.tts.enabled:
                self._toggle_voice()
            else:
                self._say("이미 목소리를 켜 두었어요!" if want_voice else "이미 목소리를 꺼 두었어요.", "happy")
            return
        target = settings_target(text)
        if target is not None:
            self.open_settings(target)
            self._say(f"'{target}' 설정을 열었어요!" if target else "설정 창을 열었어요!", "happy")
            return
        # '/'로 시작하면 명령: LLM으로 보내지 않고 바로 처리 (API 비용 없음)
        if is_command(text):
            self._run_command(text)
            return
        g = self.settings.general
        if g.stop_over_budget and over_budget(self.usage, g.budget_usd):
            self._say("이번 달 예산을 다 써서 대화는 쉬고 있어요. 설정 창 '일반' 탭에서 예산을 바꿀 수 있어요. "
                      "(알림·보안 감시·청소는 계속해요)", "sleepy")
            return
        self.window.set_busy(True)
        self._busy_since = time.monotonic()
        self._stack_dumped = False
        log.info("대화 시작")                              # 내용은 남기지 않음 (시각만)
        self.foreground.freeze()                          # '이 화면'은 말을 건 순간 보던 창
        example = make_example(self.core.profile.voice_pack())
        self.window.show_thinking(f"{example}…?" if example else "")
        self._last_request = text
        files, self.pending_files = self.pending_files, []   # 붙인 파일은 이번 대답에만 쓰고 비움
        if files:
            self._refresh_attachments()
        self.talk_requested.emit(text, files)

    def _watch_busy(self) -> None:
        """대답이 45초 넘게 안 오면, 어디서 멈췄는지 모든 스레드의 위치를 로그에 남긴다 (한 번만)."""
        if not self.window.busy or self._stack_dumped or time.monotonic() - self._busy_since < 45:
            return
        self._stack_dumped = True
        import traceback
        names = {t.ident: t.name for t in threading.enumerate()}
        lines = []
        for ident, frame in sys._current_frames().items():
            lines.append(f"--- 스레드 {names.get(ident, ident)} ---")
            lines += [l.rstrip() for l in traceback.format_stack(frame)[-12:]]
        log.warning("대답이 45초 넘게 늦어짐 — 스레드 위치:\n%s", "\n".join(lines))
        self.window.show_thinking("조금 오래 걸리고 있어요…")

    @Slot(object)
    def _on_reply(self, reply) -> None:
        self.window.set_busy(False)
        self.foreground.release()
        log.info("대답 도착 (%.1f초, 자막 %d글자)", time.monotonic() - self._busy_since, len(reply.subtitle or ""))
        if reply.tools_used:   # 무슨 도구를 썼는지만 기록 (대화 내용은 기록하지 않음)
            log.info("도구: %s", ", ".join(f"{u['name']}({'성공' if u['ok'] else '실패'})" for u in reply.tools_used))
        if reply.tools_used:
            self.chatlog.add("tool", summarize_tools(reply.tools_used).strip())
        self.chatlog.add("bangboo", reply.subtitle)
        if reply.sources:      # 웹 검색 출처는 원래 페이지 주소와 함께 보여 줌
            self.chatlog.add("tool", "출처:\n" + "\n".join(f"· {s['title']} — {s['url']}" for s in reply.sources[:6]))
        if reply.remembered:
            self.chatlog.add("tool", "기억함: " + " / ".join(
                f"{r.get('key')}: {r.get('value')}" if r.get("type") == "fact" else str(r.get("text"))
                for r in reply.remembered))
            self._refresh_memory_tab()
        # 말풍선엔 앞부분만, 대화 기록엔 전체. 잘렸으면 출처도 대화 기록에서 (말풍선 높이가 한정돼 있어서)
        subtitle = fit_bubble(reply.subtitle, has_sources=bool(reply.sources))
        if reply.sources and subtitle == reply.subtitle.strip():
            subtitle += "\n" + sources_line(reply.sources)
        if self.debug and reply.tools_used:
            subtitle += "\n" + summarize_tools(reply.tools_used).strip()
        try:
            self.window.say(reply.speech, subtitle, reply.emotion)
        except Exception:      # 말풍선 표시에서 오류가 나도 '생각하는 중'에 갇히지 않게
            log.exception("말풍선 표시 실패")
            self.window.show_notice(subtitle or "대답을 표시하지 못했어요.")
        self._speak(reply.speech)                       # 대화 답도 목소리로
        if self._pending_offer:                         # 대답을 먼저 보여 준 뒤 연결을 권함
            offer, self._pending_offer = self._pending_offer, None
            QTimer.singleShot(700, lambda: self._ask_connection(*offer))

    @Slot(str)
    def _on_error(self, message: str) -> None:
        self._pending_offer = None
        self.window.set_busy(False)
        self.foreground.release()
        log.info("대답 실패 (%.1f초)", time.monotonic() - self._busy_since)
        info = describe_error(message)   # 크레딧 부족, 키 만료, 한도 초과 등을 알아듣기 쉽게
        log.warning("대화 오류: %s (%s)", info.kind, message[:800])   # 400 등은 원인이 메시지에 있어서 전체를 남김
        self._say(info.subtitle, info.emotion)
        if info.open_api_settings:
            self.open_settings(TAB_API)
        if self.debug:   # 디버그 중이면 원문도 같이 보여 줌
            self._show_dialog("오류 원문", message)

    # ── 명령 ──────────────────────────────────────────────
    def _run_command(self, text: str) -> None:
        cmd = text.split()[0].lower()
        if cmd == "/quit":
            self.quit()
            return
        if cmd == "/hide":
            self.window.input.hide()
            self.window.hide()
            self.tray.showMessage("방부", "트레이 아이콘을 클릭하면 다시 나타나요.")
            return
        if cmd == "/usage":
            self._notice(self.usage.summary())
            return
        if cmd == "/notice":
            # 조용한 시간·한도와 상관없이 지금 상태로 인사를 해 봄 (테스트용)
            now = datetime.now()
            text, emotion = greeting_text(self.core.state, now)
            weather = self.weather_line.get()
            self._say(f"{text} {weather}" if weather else text, emotion,
                      remark=greeting_reason(self.core.state, now) or "인사 시험(/notice)")
            return
        if cmd == "/dnd":
            self._toggle_dnd()
            return
        if cmd in ("/focus", "/집중"):
            self._focus_command(text)
            return
        if cmd == "/mute":
            self._toggle_voice()
            return
        if cmd == "/listen":
            self._toggle_listen()
            return
        if cmd == "/debug":
            self.debug = not self.debug
            self._notice(f"디버그 {'켜짐: 말풍선에 사용한 도구를 같이 보여 줄게요.' if self.debug else '꺼짐'}")
            return
        if cmd in SETTINGS_COMMANDS:   # wants_settings에서 먼저 처리되지만 안전하게 한 번 더
            self.open_settings()
            return

        dev = self.settings.general.dev_mode
        if cmd == "/help":
            self._show_dialog(cmd, command_catalog.help_text(dev))
            self._notice("명령어 목록을 창으로 띄워 뒀어요. '/'를 치면 입력창에도 떠요.")
            return
        if command_catalog.find(cmd) is None:
            self._notice(command_catalog.unknown_text(text, dev))   # 오타가 LLM으로 넘어가 비용을 쓰지 않게
            return
        if cmd == "/reminders":
            text = self._reminder_command(text)
            if not text:
                return

        result = handle_command(self.core, text, APP_HELP)
        self.window.set_emotion(self.core.state.emotion())   # /energy 등으로 상태가 바뀌었을 수 있음
        if needs_dialog(result):
            self._show_dialog(cmd, result)
            self._notice(f"{cmd} 결과를 창으로 띄워 뒀어요.")
        else:
            self._notice(result)

    def _reminder_command(self, text: str) -> str:
        """'/알림 취소'(번호 없이) → 목록에서 고르기, '/알림 취소 1' → 1번째 알림.
        처리를 끝냈으면 빈 문자열, 아니면 공통 명령으로 넘길 글을 돌려준다."""
        parts = text.split()
        if len(parts) < 2 or parts[1].lower() not in ("cancel", "취소", "삭제", "지우기"):
            return text
        items = self.reminders.list()
        if not items:
            self._notice("등록된 알림이 없어요.")
            return ""
        now = datetime.now()
        if len(parts) == 2:
            labels = [f"{i}. {describe_reminder(r, now)}" for i, r in enumerate(items, 1)]
            choice, ok = QInputDialog.getItem(self.window, "방부 알림 지우기", "지울 알림을 고르세요:", labels, 0, False)
            if not ok:
                return ""
            rid = items[labels.index(choice)].id
            return f"/reminders cancel {rid}"
        if parts[2].isdigit():
            n = int(parts[2])
            if not 1 <= n <= len(items):
                self._notice(f"{n}번 알림이 없어요. 알림은 {len(items)}개예요. '/알림'으로 목록을 볼 수 있어요.")
                return ""
            return f"/reminders cancel {items[n - 1].id}"
        return f"/reminders cancel {parts[2]}"

    def _refresh_commands(self) -> None:
        """입력창의 '/' 자동완성 목록 (개발자 모드에 따라)."""
        dev = self.settings.general.dev_mode
        self.window.set_commands(command_catalog.completions(dev), command_catalog.needs_args(dev))

    def _show_dialog(self, title: str, text: str) -> None:
        box = QMessageBox(QMessageBox.Icon.NoIcon, f"방부 {title}", text, QMessageBox.StandardButton.Ok, self.window)
        box.setModal(False)
        box.finished.connect(lambda _=None, b=box: self._dialogs.remove(b) if b in self._dialogs else None)
        self._dialogs.append(box)
        box.show()

    @Slot(str)
    def _ask_approval(self, message: str) -> None:
        ok = False
        try:
            box = QMessageBox(QMessageBox.Icon.Question, "방부가 허락을 구해요", f"{message}\n\n해도 될까요?",
                              parent=self.window)
            yes = box.addButton("허락", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("거절", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(yes)
            box.exec()
            ok = box.clickedButton() is yes
        except Exception:       # 창 오류로 작업자가 2분 동안 기다리지 않게
            log.exception("허락 창 실패")
        self.chatlog.add("approval", f"{message}\n→ {'허락함' if ok else '허락하지 않음'}")
        self.bridge.answer(ok)

    @Slot(object)
    def _ask_batch_approval(self, messages: list) -> None:
        answer = None
        try:
            dlg = BatchApprovalDialog(self.window, list(messages))
            if dlg.exec():
                answer = dlg.answer
        except Exception:
            log.exception("허락 목록 창 실패")
        allowed = answer.allowed if answer else [False] * len(messages)
        skipped = [m for m, ok in zip(messages, allowed) if not ok]
        summary = f"한 번에 허락받기 {len(messages)}개 → 허락 {sum(allowed)}개"
        if skipped:
            summary += ", 뺀 것:\n" + "\n".join(f"· {m}" for m in skipped[:20]) + \
                       (f"\n· …외 {len(skipped) - 20}개" if len(skipped) > 20 else "")
        if answer and answer.allow_rest:
            summary += "\n(이번 부탁에서 이어지는 작업은 묻지 않기)"
        self.chatlog.add("approval", summary)
        self.bridge.answer_many(answer)

    @Slot(object)
    def _ask_sites(self, proposals) -> None:
        urls = SiteConfirmDialog(proposals, self.window).urls()
        proposed = ", ".join(f"{p.get('name')} {p.get('url')}" for p in proposals)
        if urls is None:
            self.chatlog.add("approval", f"검색할 사이트 확인: {proposed}\n→ 취소함")
        else:
            self.chatlog.add("approval", f"검색할 사이트 확인: {proposed}\n→ 이 사이트로 검색: {', '.join(urls)}")
        self.bridge.answer_sites(urls)

    # ── 트레이 / 메뉴 ─────────────────────────────────────
    def _menu_actions(self):
        dnd = getattr(self, "notices", None) and self.notices.do_not_disturb
        return [
            ("말 걸기", self.window.open_input),
            ("빠른 부탁", [(label, (lambda *_, t=text: self._quick(t))) for label, text in QUICK_ACTIONS]),
            self._focus_menu(),
            ("보이기 / 숨기기", self._toggle_window),
            ("놀아주기", lambda *_: self.open_play(TAB_RPS)),
            ("간식 주기", [(f"{x.emoji} {x.name}" + (f" ({x.price}P)" if x.price else ""), (lambda *_, i=x.id: self.feed(i)))
                        for x in SNACKS]),
            ("대화 기록", lambda *_: self.open_chat_log()),
            ("상태 보기", self._show_state),
            ("설정", lambda: self.open_settings()),
            ("방해 금지 끄기" if dnd else "방해 금지 켜기", self._toggle_dnd),
            ("목소리 끄기" if self.settings.tts.enabled else "목소리 켜기", self._toggle_voice),
            ("음성 명령 끄기" if self.settings.listen.enabled else "음성 명령 켜기", self._toggle_listen),
            ("-", None),
            ("종료", self.quit),
        ]

    # ── 전역 단축키 ───────────────────────────────────────
    @Slot()
    def _apply_hotkeys(self) -> None:
        self.hotkeys.apply(self.settings.hotkeys)
        self._show_hotkey_status()
        h = self.settings.hotkeys
        log.info("전역 단축키: %s (%d개 등록, %d개 문제)", "켜짐" if h.enabled else "꺼짐",
                 len(self.hotkeys.thread.registered), len(self.hotkeys.problems) + len(self.hotkeys.thread.failed))

    @Slot(bool)
    def _on_hotkeys_editing(self, editing: bool) -> None:
        self.hotkeys.suspend(editing)
        self._show_hotkey_status()
        if not editing and self.settings.hotkeys.enabled:
            failed = len(self.hotkeys.thread.failed) + len(self.hotkeys.problems)
            done = len(self.hotkeys.thread.registered)
            if failed:
                self._notice(f"단축키 {done}개를 켰어요. {failed}개는 다른 프로그램이 쓰거나 쓸 수 없는 키라 못 켰어요 ('단축키' 탭에서 확인).")

    def _show_hotkey_status(self) -> None:
        tab = getattr(self.settings_dialog, "hotkey_tab", None) if self.settings_dialog else None
        if tab is not None:
            tab.set_status(self.hotkeys.status())

    @Slot(str, str)
    def _on_hotkey(self, action: str, copied: str) -> None:
        log.info("단축키: %s%s", action, f" (복사: {copied})" if copied else "")
        if action == "talk":
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()
            self.window.open_input()
        elif action == "toggle":
            self._toggle_window()
        elif action == "log":
            self.open_chat_log()
        elif action == "focus":
            self._focus_command("/focus stop" if self.focus.active else "/focus 25")
        elif action in HOTKEY_MESSAGES:
            if copied == "skipped":
                self._notice("터미널에서는 Ctrl+C가 '멈추기'라서 자동 복사를 하지 않았어요. 복사해 둔 글로 할게요.")
            elif copied == "busy":
                self._notice("단축키를 떼고 나서 복사하려 했는데 계속 눌려 있었어요. 복사해 둔 글로 할게요.")
            self._quick(HOTKEY_MESSAGES[action])

    # ── 놀아주기·간식 ─────────────────────────────────────
    def open_play(self, tab: str | None = None) -> None:
        if self.play_window is None:
            self.play_window = PlayWindow(self.play, self._energy_now, name=lambda: self.settings.character.name)
            self.play_window.outcome.connect(self._on_play_outcome)
        self.play_window.open_tab(tab or TAB_SNACK)

    def _energy_now(self) -> float:
        self.core.state.tick()
        return self.core.state.energy

    def feed(self, snack_id: str) -> None:
        """메뉴에서 바로 간식 주기 (놀이 창 없이)."""
        self._on_play_outcome(self.play.feed(snack_id))
        if self.play_window is not None:
            self.play_window.refresh()

    @Slot(object)
    def _on_play_outcome(self, out) -> None:
        if any(out.effect):
            self.core.state.apply_effect(*out.effect)
            try:
                self.core.state.save(self.core.data_dir / "state.json")
            except OSError:
                log.warning("상태 저장 실패", exc_info=True)
        if not out.announce:
            return
        self.window.show()
        self._say(out.text, out.emotion)
        if out.fx:
            lead = next((x.emoji for x in SNACKS if out.text.startswith(x.emoji)), "")
            try:
                play_fx(self.window, self.window.character, out.fx, lead)
            except Exception:
                log.exception("화면 효과 실패")

    @Slot(str)
    def _notice(self, text: str) -> None:
        """작은 알림 말풍선 (도구 알림·명령 결과 등). 대화 기록에도 남김."""
        self.chatlog.add("notice", text)
        self.window.show_notice(text)

    def open_chat_log(self) -> None:
        if self.chatlog_window is None:
            self.chatlog_window = ChatLogWindow(self.chatlog, lambda: self.core.profile.name, self.window.history)
            self.chatlog_window.message_sent.connect(self._on_message)        # 여기서 보낸 말도 똑같이 처리
            self.window.busy_changed.connect(self.chatlog_window.set_busy)
            self.chatlog_window.set_busy(self.window.busy)
            self.chatlog_window.files_dropped.connect(self._on_files_dropped)
            self.chatlog_window.attachments_cleared.connect(self._clear_attachments)
            self.chatlog_window.set_attachments(self._attachment_names())
        self.chatlog_window.show()
        self.chatlog_window.raise_()
        self.chatlog_window.activateWindow()

    @Slot()
    def _refresh_memory_tab(self) -> None:
        tab = getattr(self.settings_dialog, "memory_tab", None) if self.settings_dialog else None
        if tab is not None and tab.isVisible():
            tab.reload()

    def _quick(self, text: str) -> None:
        """메뉴의 빠른 부탁: 주인이 입력창에 친 것과 똑같이 처리."""
        if self.window.busy:
            self._notice("지금 다른 대답을 만드는 중이에요. 끝나면 다시 눌러 주세요.")
            return
        self.window.show()
        self._on_message(text)

    def _tray_icon(self) -> QIcon:
        path = find_character_image("neutral")
        return QIcon(load_pixmap(path, 64)) if path else QIcon()

    def _on_tray_activated(self, reason) -> None:
        # 트레이 아이콘을 왼쪽 클릭하면 보이기/숨기기
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self._toggle_window()

    def _toggle_window(self) -> None:
        if self.window.isVisible():
            self.window.hide()
        else:
            self.window.show()
            self.window.raise_()

    def _show_state(self) -> None:
        if self.window.busy:   # 작업자 스레드가 상태를 바꾸는 중이면 건드리지 않음
            self._notice("지금 생각하는 중이라 잠시 뒤에 다시 봐 주세요.")
            return
        self.core.state.tick()
        self.window.show()
        self.window.set_emotion(self.core.state.emotion())
        self._notice(self.core.state.to_prompt())

    # ── 능동 트리거 ───────────────────────────────────────
    @Slot()
    def _check_notices(self) -> None:
        # 대답을 만드는 중이거나 게임·영상 같은 전체 화면 앱을 쓰는 중이면 다음으로 미룸
        busy = self.window.busy or is_fullscreen_app_active()
        for notice in self.notices.poll(busy=busy):
            self._deliver(notice)

    @Slot()
    def _check_reminders(self) -> None:
        if self.window.busy:      # 대답을 만드는 중이면 끝난 뒤에 (말풍선이 겹치지 않게)
            return
        due = self.reminders.pop_due()
        if due:
            self._ring(due)

    def _ring(self, due: list[DueReminder]) -> None:
        now = datetime.now()
        texts = [alarm_text(d, now) for d in due]
        log.info("일정 알림 %d개", len(due))
        # 게임·전체 화면이어도 보이게 트레이 알림을 항상 함께 띄움
        for text in texts:
            self.tray.showMessage(f"⏰ {self.core.profile.name}", text)
        self.window.show()
        self.window.raise_()
        if len(texts) == 1:
            self._say(texts[0], "excited", alarm=True, remark="주인이 맞춰 둔 알림 시각이 되어서 알려 줌")
        else:
            self._say(f"알림이 {len(texts)}개 있어요! " + " / ".join(d.reminder.message for d in due), "excited",
                      alarm=True, remark="주인이 맞춰 둔 알림 시각이 되어서 알려 줌")

    def _current_state(self):
        """트리거가 볼 지금 상태 (흐른 시간을 반영해서)."""
        self.core.state.tick()
        return self.core.state

    def _deliver(self, notice: Notice) -> None:
        log.info("알림: %s (%s)", notice.id.split(":", 1)[0], notice.priority)
        text = notice.text
        if notice.action == "open_settings:API 키":
            text += " ('API 키 바꿔줘'라고 하면 설정 창을 열어 드릴게요.)"
        if notice.action == f"open_settings:{TAB_SECURITY}" and notice.priority == "urgent":
            self.tray.showMessage(self.core.profile.name, text)   # 보안 긴급 알림은 트레이에도 남김
        if not self.window.isVisible():
            if notice.priority == "urgent":
                self.window.show()        # 긴급하면 숨어 있다가도 나옴
            else:
                self.tray.showMessage(self.core.profile.name, text)   # 아니면 트레이 알림만
                self.core.note_remark(text, notice.reason or "먼저 알림을 보냄 (트레이 알림)")
                return
        self._say(text, notice.emotion, remark=notice.reason or "먼저 알림을 보냄")

    def _save_cleanup(self, cleanup) -> None:
        self.settings.cleanup = cleanup
        try:
            self.settings.save()
        except (ValueError, OSError):
            pass   # 설정 파일이 깨져 있으면 기록만 못 함 (정리는 이미 끝남)

    @Slot()
    def _maybe_cleanup(self) -> None:
        # 게임 중이면 디스크를 건드리지 않게 다음으로 미룸
        if not is_fullscreen_app_active():
            self.cleaner.run_if_due()

    # ── 집중 모드 ─────────────────────────────────────────
    def _dnd_now(self) -> bool:
        return bool(getattr(self, "notices", None) and self.notices.do_not_disturb)

    def _set_dnd(self, on: bool) -> None:
        if getattr(self, "notices", None) is not None and self.notices.do_not_disturb != on:
            self.notices.set_do_not_disturb(on)

    @Slot()
    def _tick_focus(self) -> None:
        if not self.focus.active:
            if self._focus_key is not None:
                self._sync_focus()
            return
        if not self.window.busy:                 # 대답을 만드는 중이면 끝난 뒤에 (말풍선이 겹치지 않게)
            for event in self.focus.poll():
                log.info("집중 모드: %s", event.kind)
                if event.focus_minutes:                  # 집중을 끝냄 → 간식 포인트 + 칭찬
                    got = self.play.focus_reward(event.focus_minutes)
                    self.core.state.apply_effect(8, 0, 1)
                    if got:
                        event.text += f" 간식 포인트 +{got}! (지금 {self.play.points}점)"
                    if self.play_window is not None:
                        self.play_window.refresh()
                self.tray.showMessage(f"🍅 {self.core.profile.name}", event.text)
                self.window.show()
                self.window.raise_()
                self._say(event.text, "excited" if event.kind == "done" else "happy", alarm=True)
        self._sync_focus()

    @Slot()
    def _sync_focus(self) -> None:
        """남은 시간 표시 + 단계가 바뀌었을 때만 방해 금지 맞추기 (중간에 주인이 직접 바꾼 건 그대로 둠)."""
        badge = self.focus.badge()
        self.window.set_badge(badge)
        key = self.focus.phase_key()
        if key == self._focus_key:
            return
        self._focus_key = key
        session = self.focus.session
        if session is not None and session.phase == "focus":
            self._set_dnd(True)
        elif session is not None:                         # 쉬는 시간: 켜기 전 상태로
            self._set_dnd(bool(session.dnd_before))
        else:
            restore = self.focus.take_dnd_restore()
            if restore is not None:
                self._set_dnd(restore)
        name = self.core.profile.name
        self.tray.setToolTip(f"{name} (v{__version__})" + (f" — {badge}" if badge else ""))
        self.tray.setContextMenu(self.window.build_menu(self._menu_actions()))

    def _focus_menu(self):
        if not self.focus.active:
            return ("집중 모드 (25분)", lambda *_: self._focus_command("/focus 25"))
        paused = self.focus.session is not None and self.focus.session.paused_left is not None
        return ("집중 모드", [
            ("다시 시작" if paused else "잠깐 멈추기", lambda *_: self._focus_command("/focus resume" if paused else "/focus pause")),
            ("5분 더", lambda *_: self._focus_extend(5)),
            ("지금 상태", lambda *_: self._focus_command("/focus")),
            ("끝내기", lambda *_: self._focus_command("/focus stop")),
        ])

    def _focus_extend(self, minutes: int) -> None:
        try:
            self.focus.extend(minutes)
        except Exception as e:
            self._notice(str(e))
            return
        self._sync_focus()
        self._notice(f"{minutes}분 늘렸어요. {self.focus.status_text()}")

    def _focus_command(self, text: str) -> None:
        """/focus 명령과 메뉴: LLM 없이 바로 (API 비용 없음)."""
        try:
            cmd = parse_focus_command(text)
            if cmd.action == "start":
                session = self.focus.start(cmd.minutes, cmd.break_minutes, cmd.rounds, dnd_before=self._dnd_now())
                message, emotion = start_text(session), "happy"
            elif cmd.action == "stop":
                done, _ = self.focus.stop()
                message = f"집중 모드를 끝냈어요. 이번에 {minutes_text(done)} 집중했어요." if done else "집중 모드를 끝냈어요."
                emotion = "neutral"
            elif cmd.action == "pause":
                self.focus.pause()
                message, emotion = f"잠깐 멈췄어요. {self.focus.status_text()}", "neutral"
            elif cmd.action == "resume":
                self.focus.resume()
                message, emotion = f"다시 시작해요! {self.focus.status_text()}", "happy"
            else:
                self._notice(self.focus.status_text())
                return
        except Exception as e:                    # ValueError(사용법), ToolError(이미 집중 중 등)
            self._notice(str(e))
            return
        self._sync_focus()
        self.window.show()
        self._say(message, emotion)

    def _toggle_dnd(self) -> None:
        on = not self.notices.do_not_disturb
        self.notices.set_do_not_disturb(on)
        self.tray.setContextMenu(self.window.build_menu(self._menu_actions()))
        if on:
            self._say("방해 금지 모드예요. 급한 일만 말할게요.", "sleepy")
        else:
            self._say("방해 금지 모드를 껐어요. 알려 드릴 게 생기면 말할게요!", "happy")

    def come_forward(self) -> None:
        """방부를 또 실행하려고 하면: 새로 켜지 않고 지금 방부가 앞으로 나옴."""
        self.window.show()
        self.window.raise_()
        self._say("저 여기 있어요! 방부는 하나만 있으면 돼요~", "happy")

    def _facts(self) -> dict[str, str]:
        mem = self.core.memory
        with mem.lock:
            return {k: str(v.get("value", "")) for k, v in mem.facts.facts.items()}

    def _episodes(self) -> list[tuple[str, str, datetime]]:
        mem = self.core.memory
        with mem.lock:
            return [(e.id, e.text, e.created_at) for e in mem.episodes.episodes]

    GOODBYE_MS = 3_200

    def quit(self, *_args) -> None:
        """작별 인사를 하고 잠시 뒤 종료. 인사 중에 한 번 더 종료하면 바로 끔."""
        if self._quitting:
            self._shutdown()
            return
        self._quitting = True
        log.info("작별 인사")
        for timer in (self.notice_timer, self.reminder_timer, self.focus_timer):
            timer.stop()                      # 인사하는 동안 다른 알림이 끼어들지 않게
        self.core.state.tick()
        text, emotion = farewell_text(self.core.state, datetime.now())
        try:
            self.window.input.hide()
            self.window.show()
            self.window.raise_()
            self._say(text, emotion)
        except Exception:
            log.exception("작별 인사 표시 실패")
        self._goodbye_deadline = time.monotonic() + 8.0
        QTimer.singleShot(self.GOODBYE_MS, self._finish_goodbye)

    def _finish_goodbye(self) -> None:
        """작별 인사 목소리가 아직 나오는 중이면 끝날 때까지 조금 더 기다림 (최대 8초)."""
        try:
            from PySide6.QtMultimedia import QMediaPlayer
            playing = self.voice.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        except Exception:
            playing = False
        if playing and time.monotonic() < self._goodbye_deadline:
            QTimer.singleShot(300, self._finish_goodbye)
            return
        self._shutdown()

    def _shutdown(self) -> None:
        if getattr(self, "_shut", False):
            return
        self._shut = True
        log.info("방부 종료")
        if self.chatlog_window is not None:
            self.chatlog_window.close()
        if self.play_window is not None:
            self.play_window.close()
        self.chatlog.clear()                 # 대화 기록은 남기지 않음
        self.notice_timer.stop()
        self.reminder_timer.stop()
        self.focus_timer.stop()
        self.hotkeys.stop()
        self.voice.stop()
        if self.mic is not None:
            self.mic.stop()
        self.cleanup_timer.stop()
        self.scan_loop.stop()
        self.indexer.stop()
        self.mcp.stop_all()               # MCP 서버 프로그램들도 같이 끔
        self.core.save()
        self.tray.hide()
        self.worker_thread.quit()
        self.worker_thread.wait(3000)
        self.app.quit()


def main() -> None:
    std_fixed = ensure_std_streams()   # 콘솔 없는 .exe: 표준 출력이 없으면 라이브러리가 쓰다 죽음 (가장 먼저)
    # 묶음 점검: Bangboo.exe --selftest 결과파일  (build.ps1이 빌드 직후 실행. 창을 띄우지 않음)
    if "--selftest" in sys.argv:
        from logic_core.selftest import main as selftest
        i = sys.argv.index("--selftest")
        out = sys.argv[i + 1] if len(sys.argv) > i + 1 else None
        sys.exit(selftest(out))
    # 어디서 실행되든(자동 실행, 바로가기) 사용자 폴더를 기준으로 data·config를 찾게
    # (개발 중: 프로젝트 폴더 / .exe: %LOCALAPPDATA%\BangbooButler)
    os.chdir(prepare_user_dir())
    log_path = setup_logging()
    log.info("방부 v%s 시작 (폴더: %s, 로그: %s)", __version__, Path.cwd(), log_path)
    if std_fixed:
        log.info("콘솔 없이 실행: 표준 %s을 빈 곳으로 연결", "·".join(std_fixed))
    load_dotenv()   # 예전 방식(.env의 키)도 계속 지원
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)   # 창을 숨겨도 트레이에서 계속 실행

    if notify_running_instance():          # 이미 켜져 있으면 그 방부를 앞으로 불러내고 끝
        log.info("이미 실행 중이라 종료")
        sys.exit(0)

    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, "방부", "시스템 트레이를 사용할 수 없어요.")
        sys.exit(1)

    # 배경 스레드들이 큰 패키지를 동시에 처음 불러오다 깨지지 않게, 공통 하위 패키지를 먼저 (logic_core/imports.py)
    loaded = preload(log=log.warning)
    log.info("미리 불러옴: %s", ", ".join(loaded) or "(없음)")

    try:
        bangboo = BangbooApp(app)
    except Exception as e:
        log.exception("시작 실패")
        QMessageBox.critical(None, "방부", f"방부를 깨우지 못했어요.\n\n{type(e).__name__}: {e}")
        sys.exit(1)

    single = SingleInstanceServer(bangboo.come_forward)   # 나중에 또 켜면 이 방부가 나옴
    app.aboutToQuit.connect(bangboo.core.save)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
