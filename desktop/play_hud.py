"""놀아주기 창 HUD(레트로)에 들어갈 글·기록 타일 계산. Qt 없이 테스트할 수 있게 분리."""

from __future__ import annotations

from desktop.settings_hud import Tile
from logic_core.play import FREE_SNACKS_PER_DAY

TAB_SNACK, TAB_RPS, TAB_REACTION, TAB_UPDOWN = "간식", "가위바위보", "반응속도", "숫자 맞히기"

PLAY_NAV: dict[str, tuple[str, str]] = {
    TAB_SNACK: ("SNACK", "기본 간식은 하루 3번 효과, 특별 간식은 포인트로 사요."),
    TAB_RPS: ("RPS", "가위바위보 한 판! 이기면 1포인트예요."),
    TAB_REACTION: ("REACT", "라임색으로 바뀌는 순간 클릭! 최고 기록을 깨면 2포인트."),
    TAB_UPDOWN: ("UPDOWN", "제가 생각한 1~100 사이 숫자를 맞혀 보세요!"),
}


def play_code(tab: str, index: int) -> str:
    return f"{PLAY_NAV.get(tab, (tab.upper(), ''))[0]} // {index + 1:02d}"


def play_tip(tab: str) -> str:
    return PLAY_NAV.get(tab, ("", "웅나?"))[1] or "웅나?"


def record_tiles(book) -> list[Tile]:
    """오늘·전체 기록 6칸 (값이 있으면 라임색으로 켜짐)."""
    r = book.rec
    rps = r.rps or {}
    win, lose, draw = rps.get("win", 0), rps.get("lose", 0), rps.get("draw", 0)
    return [
        Tile("POINT", TAB_SNACK, book.points > 0, f"{book.points}P"),
        Tile("SNACK", TAB_SNACK, book.free_left() > 0, f"{book.free_left()}/{FREE_SNACKS_PER_DAY} 남음"),
        Tile("WIN", TAB_RPS, win > 0, f"{win}승 {lose}패 {draw}무"),
        Tile("REACT", TAB_REACTION, r.reaction_best_ms > 0,
             f"{r.reaction_best_ms}ms" if r.reaction_best_ms else "기록 없음"),
        Tile("UPDOWN", TAB_UPDOWN, r.updown_best > 0, f"{r.updown_best}번" if r.updown_best else "기록 없음"),
        Tile("TODAY", TAB_RPS, book.game_points_left() > 0, f"+{book.game_points_left()}P 가능"),
    ]


def play_ticker(book, name: str) -> list[tuple[str, str]]:
    msgs = [
        (f"★ 간식 포인트 {book.points}P", "lime"),
        (f"◆ 기본 간식 {book.free_left()}/{FREE_SNACKS_PER_DAY}번 남음", "cyan"),
    ]
    left = book.game_points_left()
    if left:
        msgs.append((f"▲ 오늘 게임으로 {left}점 더 모을 수 있어요", "orange"))
    else:
        msgs.append(("▲ 오늘 게임 포인트는 다 모았어요 — 그래도 같이 놀아요!", "pink"))
    msgs.append((f"● {name} 놀이 모드 온라인 // 집중 모드 5분 = 1포인트", "cream"))
    return msgs
