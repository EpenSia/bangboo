"""설정창 HUD(레트로 테마)에 들어갈 글·상태 계산. Qt 없이 테스트할 수 있게 분리했다.

- 왼쪽 내비게이션 카드: 탭마다 영문 코드("GENERAL // 01")와 방부 한마디
- 오른쪽 '시스템 스캔' 타일: 주요 기능이 켜져 있는지 (누르면 그 탭으로)
- 위쪽 전광판 문구
"""

from __future__ import annotations

from dataclasses import dataclass

from desktop.ui_logic import (
    TAB_API, TAB_APPEARANCE, TAB_APPS, TAB_CHARACTER, TAB_CLEANUP, TAB_GENERAL, TAB_HOTKEY, TAB_LISTEN, TAB_MCP,
    TAB_MEMORY, TAB_RAG, TAB_SECURITY, TAB_VOICE, TAB_WEB,
)

# 탭 이름 → (영문 코드, 방부 한마디)
NAV_META: dict[str, tuple[str, str]] = {
    TAB_GENERAL: ("GENERAL", "대화 모델, 예산, 알림 규칙, 화면 테마를 여기서 정해요."),
    TAB_API: ("ACCESS", "제 두뇌 열쇠(API 키)예요. 키는 Windows 자격 증명에 안전하게 보관해요."),
    TAB_CHARACTER: ("PROFILE", "제 이름이랑 성격, 말소리를 바꿀 수 있어요. 웅나!"),
    TAB_VOICE: ("VOICE", "말소리를 진짜 목소리로 들려 드릴 수 있어요."),
    TAB_LISTEN: ("LISTEN", "호출어로 부르면 귀를 쫑긋 세울게요."),
    TAB_APPEARANCE: ("SKIN", "감정마다 제 그림을 바꿀 수 있어요. 예쁘게 부탁해요!"),
    TAB_APPS: ("APPS", "'열어줘'로 실행할 앱을 등록해요."),
    TAB_WEB: ("WEB", "즐겨찾기 사이트와 브라우저, 문서 폴더를 정해요."),
    TAB_SECURITY: ("GUARD", "수상한 파일을 감시하고 격리해요. 경계 태세!"),
    TAB_CLEANUP: ("CLEAN", "임시 파일을 치우고 메모리 상태를 확인해요."),
    TAB_RAG: ("SEARCH", "등록한 폴더의 문서를 찾아서 대답에 써요."),
    TAB_MCP: ("LINK", "다른 프로그램의 도구를 연결해요. 권한은 꼭 '허락받기'로!"),
    TAB_HOTKEY: ("HOTKEY", "어디서든 단축키로 저를 부를 수 있어요."),
    TAB_MEMORY: ("MEMORY", "제가 기억하는 주인님 이야기예요. 고치고 지울 수 있어요."),
}

ACCENTS = ("lime", "orange", "cyan", "pink")   # 선택 안 된 카드의 코드 글자색 (순서대로 돌아가며)


def nav_code(tab: str, index: int) -> str:
    eng = NAV_META.get(tab, (tab.upper(), ""))[0]
    return f"{eng} // {index + 1:02d}"


def nav_tip(tab: str) -> str:
    return NAV_META.get(tab, ("", "웅나?"))[1] or "웅나?"


def nav_accent(index: int) -> str:
    return ACCENTS[index % len(ACCENTS)]


@dataclass(frozen=True)
class Tile:
    code: str     # 타일 위 큰 글자 (KEY, VOICE…)
    tab: str      # 누르면 열 탭
    on: bool
    detail: str   # 타일 아래 작은 글자 (ON / OFF / 2개)


def status_tiles(settings, has_key: bool, tabs: list[str] | None = None) -> list[Tile]:
    """주요 기능 6개의 켜짐 상태. tabs가 주어지면 그 탭이 있는 것만."""
    def onoff(v: bool) -> str:
        return "ON" if v else "OFF"
    servers = len(getattr(getattr(settings, "mcp", None), "servers", []) or [])
    tiles = [
        Tile("KEY", TAB_API, has_key, "READY" if has_key else "NO KEY"),
        Tile("VOICE", TAB_VOICE, bool(settings.tts.enabled), onoff(settings.tts.enabled)),
        Tile("MIC", TAB_LISTEN, bool(settings.listen.enabled), onoff(settings.listen.enabled)),
        Tile("MCP", TAB_MCP, servers > 0, f"{servers}개" if servers else "OFF"),
        Tile("DOCS", TAB_RAG, bool(settings.rag.enabled), onoff(settings.rag.enabled)),
        Tile("HOTKEY", TAB_HOTKEY, bool(settings.hotkeys.enabled), onoff(settings.hotkeys.enabled)),
    ]
    if tabs is not None:
        tiles = [t for t in tiles if t.tab in tabs]
    return tiles


def tiles_score(tiles: list[Tile]) -> str:
    return f"{sum(t.on for t in tiles)} / {len(tiles)}"


def ticker_messages(settings, has_key: bool, calls: int, cost: float | None) -> list[tuple[str, str]]:
    """전광판 문구 (글, 색 이름). 색 이름은 lime/orange/cyan/pink/cream."""
    msgs: list[tuple[str, str]] = []
    if has_key:
        msgs.append(("● API LINK OK // 두뇌 연결 양호", "lime"))
    else:
        msgs.append(("▲ [WARNING] API 키가 없어요 — ACCESS 탭에서 등록", "pink"))
    cost_txt = f"${cost:.2f}" if cost is not None else "계산 불가"
    msgs.append((f"★ 이번 달 {calls}번 호출 // 예상 비용 {cost_txt}", "cream"))
    budget = settings.general.budget_usd
    if budget > 0:
        msgs.append((f"◆ 월 예산 ${budget:.2f}", "cyan"))
    servers = len(settings.mcp.servers or [])
    if servers:
        msgs.append((f"◆ MCP 서버 {servers}개 연결 대기", "cyan"))
    msgs.append((f"▲ {settings.character.name} 집사 펌웨어 가동 중 — 설정 터미널 온라인", "orange"))
    return msgs
