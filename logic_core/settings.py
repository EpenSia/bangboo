"""방부 설정 파일(config/settings.json) 읽기·쓰기.

settings.json에는 개인 앱 경로가 들어가므로 Git에 올리지 않는다.
처음에는 config/settings.example.json을 복사해서 만든다.
"""

from __future__ import annotations

import copy
import json
from dataclasses import asdict, dataclass, field
from datetime import time
from pathlib import Path

from logic_core.abilities.cleanup import CleanupSettings
from logic_core.abilities.web import DEFAULT_BOOKMARKS
from logic_core.rag.assistant import RagSettings
from logic_core.triggers import NoticePolicy
from logic_core.listen import ListenSettings
from logic_core.mcp import McpSettings
from logic_core.hotkeys import HotkeySettings
from logic_core.tts import TtsSettings
from logic_core.persona import CharacterProfile

DEFAULT_LOCATION = {"name": "서울", "latitude": 37.5665, "longitude": 126.9780}


@dataclass
class GeneralSettings:
    """설정 창 '일반' 탭: 모델, 예산, 알림 규칙."""
    model_chat: str = ""            # 비우면 BANGBOO_MODEL 환경변수 → Sonnet 5.5
    model_docs: str = ""            # 비우면 대화 모델과 같음
    budget_usd: float = 0.0         # 월 예산 (0 = 끔)
    stop_over_budget: bool = False  # 예산을 넘으면 대화 쉬기
    quiet_start: str = "23:00"
    quiet_end: str = "08:00"
    daily_limit: int = 5
    check_updates: bool = True      # 하루 한 번 새 버전 확인 (GitHub Releases)
    screen_permission: str = "approve"   # 화면 설명: approve(찍을 때마다 허락) / notify(알리고 바로)
    web_permission: str = "approve"      # 웹 페이지 읽기(링크 요약): approve / notify
    theme: str = "retro"                 # 화면 테마: retro(브라운관·카세트) / classic(처음 디자인)
    web_search: bool = True              # 인터넷 검색 (Claude 웹 검색: 1,000번에 $10, 대답 한 번에 최대 3번)
    dev_mode: bool = False               # 개발자 모드: 시험용 '/' 명령(/notice, /energy, /debug, /state) 보이기

    @classmethod
    def from_dict(cls, data: dict | None) -> GeneralSettings:
        data, d = data or {}, cls()
        def hhmm(value, default):
            try:
                time.fromisoformat(str(value))
                return str(value)
            except ValueError:
                return default
        return cls(
            model_chat=str(data.get("model_chat") or ""),
            model_docs=str(data.get("model_docs") or ""),
            budget_usd=max(0.0, float(data.get("budget_usd") or 0)),
            stop_over_budget=bool(data.get("stop_over_budget", False)),
            quiet_start=hhmm(data.get("quiet_start", d.quiet_start), d.quiet_start),
            quiet_end=hhmm(data.get("quiet_end", d.quiet_end), d.quiet_end),
            daily_limit=max(0, int(data.get("daily_limit", d.daily_limit))),
            check_updates=bool(data.get("check_updates", True)),
            screen_permission=data.get("screen_permission") if data.get("screen_permission") in ("approve", "notify")
            else "approve",
            web_permission=data.get("web_permission") if data.get("web_permission") in ("approve", "notify")
            else "approve",
            theme=data.get("theme") if data.get("theme") in ("retro", "classic") else "retro",
            web_search=bool(data.get("web_search", True)),
            dev_mode=bool(data.get("dev_mode", False)),
        )

    def to_dict(self) -> dict:
        return asdict(self)

    def notice_policy(self) -> NoticePolicy:
        return NoticePolicy(time.fromisoformat(self.quiet_start), time.fromisoformat(self.quiet_end), self.daily_limit)


@dataclass
class Settings:
    location: dict = field(default_factory=lambda: dict(DEFAULT_LOCATION))
    # {"앱 이름": {"path": "...", "aliases": ["별칭", ...]}}
    apps: dict = field(default_factory=dict)
    character: CharacterProfile = field(default_factory=CharacterProfile)
    # {"사이트 이름": {"url": "https://...", "aliases": [...]}} — 처음엔 기본 즐겨찾기
    bookmarks: dict = field(default_factory=lambda: copy.deepcopy(DEFAULT_BOOKMARKS))
    browser: str = ""          # 웹을 열 브라우저 (등록된 앱 이름). 비우면 기본 브라우저
    documents_dir: str = ""    # 문서를 저장할 폴더. 비우면 문서\방부 문서
    cleanup: CleanupSettings = field(default_factory=CleanupSettings)   # 임시 파일 자동 정리
    rag: RagSettings = field(default_factory=RagSettings)                # 문서 검색 (등록한 폴더)
    general: GeneralSettings = field(default_factory=GeneralSettings)    # 모델·예산·알림 규칙
    tts: TtsSettings = field(default_factory=TtsSettings)                # 목소리 (말소리를 실제 소리로)
    listen: ListenSettings = field(default_factory=ListenSettings)       # 음성 명령 ("방부야, ~해줘")
    mcp: McpSettings = field(default_factory=McpSettings)                # MCP 서버 (다른 프로그램의 도구)
    hotkeys: HotkeySettings = field(default_factory=HotkeySettings)      # 전역 단축키 (기본 꺼짐)
    path: Path = Path("config/settings.json")   # 저장할 위치 (파일 내용에는 안 들어감)

    @classmethod
    def load(cls, path: str | Path = "config/settings.json") -> Settings:
        path = Path(path)
        if not path.exists():
            return cls(path=path)
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            location=data.get("location") or dict(DEFAULT_LOCATION),
            apps=data.get("apps") or {},
            character=CharacterProfile.from_dict(data.get("character")),
            bookmarks=data["bookmarks"] if isinstance(data.get("bookmarks"), dict) else copy.deepcopy(DEFAULT_BOOKMARKS),
            browser=str(data.get("browser") or ""),
            documents_dir=str(data.get("documents_dir") or ""),
            cleanup=CleanupSettings.from_dict(data.get("cleanup")),
            rag=RagSettings.from_dict(data.get("rag")),
            general=GeneralSettings.from_dict(data.get("general")),
            tts=TtsSettings.from_dict(data.get("tts")),
            listen=ListenSettings.from_dict(data.get("listen")),
            mcp=McpSettings.from_dict(data.get("mcp")),
            hotkeys=HotkeySettings.from_dict(data.get("hotkeys")),
            path=path,
        )

    def save(self) -> None:
        """설정 창에서 바꾼 값을 저장한다. 파일에 있던 다른 항목(직접 넣은 것)은 그대로 둔다."""
        data = {}
        if self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError as e:   # 형식이 깨졌거나 UTF-8이 아님(메모장 ANSI 저장 등)
                # 직접 고친 파일이 깨져 있으면 덮어쓰지 않음 (앱 경로 등을 잃지 않게)
                raise ValueError(f"{self.path} 파일 형식이 깨져 있어서 저장하지 않았어요. 파일을 확인해 주세요. ({e})") from e
        data.update({
            "location": self.location, "apps": self.apps, "character": self.character.to_dict(),
            "bookmarks": self.bookmarks, "browser": self.browser, "documents_dir": self.documents_dir,
            "cleanup": self.cleanup.to_dict(), "rag": self.rag.to_dict(), "general": self.general.to_dict(),
            "tts": self.tts.to_dict(), "listen": self.listen.to_dict(),
            "mcp": self.mcp.to_dict(), "hotkeys": self.hotkeys.to_dict(),
        })
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def documents_folder(self) -> Path:
        from logic_core.abilities.documents import default_documents_dir
        return Path(self.documents_dir) if self.documents_dir.strip() else default_documents_dir()
