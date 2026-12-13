"""'/' 명령 목록 한곳 정리: 설명, 한국어 별칭, 개발자 모드 전용 여부.

입력창 자동완성, /help, 별칭 풀기, 개발자 모드 검사가 모두 이 목록을 본다 (Qt 없이 테스트 가능).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Command:
    name: str                       # 원래 이름 (/dnd)
    desc: str                       # 한 줄 설명 (자동완성·도움말)
    aliases: tuple[str, ...] = field(default_factory=tuple)   # 한국어 등 다른 이름 (/방해금지)
    dev: bool = False               # True면 개발자 모드에서만 보이고 실행됨
    usage: str = ""                 # 인자 예시 (/focus 25)


CATALOG: tuple[Command, ...] = (
    # ── 자주 쓰는 것 ──
    Command("/help", "명령어 목록 보기", ("/도움말", "/명령어")),
    Command("/dnd", "방해 금지 켜기·끄기 (켜면 급한 알림만)", ("/방해금지", "/조용히")),
    Command("/focus", "집중 모드 (25분 집중 + 5분 휴식)", ("/집중",),
            usage="/focus 25 · /focus 50 10 4 · /focus stop · pause · resume"),
    Command("/reminders", "등록된 알림 보기·지우기", ("/알림",), usage="/알림 · /알림 취소 · /알림 취소 1"),
    Command("/mute", "목소리(소리) 켜기·끄기", ("/소리", "/음소거")),
    Command("/listen", "음성 명령(\"방부야, ~해줘\") 켜기·끄기", ("/듣기", "/음성명령")),
    Command("/usage", "이번 달 API 사용량·예상 비용", ("/사용량",)),
    Command("/log", "대화 기록 창 열기", ("/기록", "/대화기록")),
    Command("/memory", "설정 '기억' 탭 (방부가 기억하는 것 보기·지우기)", ("/기억",)),
    Command("/tools", "방부가 할 수 있는 일 보기", ("/도구",)),
    Command("/play", "놀아주기 창 (가위바위보·반응속도·숫자 맞히기)", ("/놀이", "/놀자")),
    Command("/snack", "간식 주기", ("/간식",)),
    # ── 설정 창 ──
    Command("/option", "설정 창 열기", ("/설정", "/옵션", "/settings")),
    Command("/general", "설정 '일반' 탭 (자동 실행, 모델, 예산, 알림 규칙, 개발자 모드)", ("/일반",)),
    Command("/docs", "설정 '문서 검색' 탭 (방부가 읽을 문서 폴더 등록)", ("/문서",)),
    Command("/apps", "설정 '앱' 탭 (실행할 앱 등록)", ("/앱",)),
    Command("/web", "설정 '웹·문서' 탭 (즐겨찾기 사이트, 브라우저)", ("/웹",)),
    Command("/security", "설정 '보안' 탭 (감시, 발견 항목, 격리 파일)", ("/보안",)),
    Command("/clean", "설정 '청소' 탭 (임시 파일 정리, 자동 청소)", ("/청소",)),
    Command("/mcp", "설정 'MCP' 탭 (외부 도구 서버 연결)", ("/외부도구",)),
    Command("/voice", "설정 '목소리' 탭", ("/목소리",)),
    Command("/mic", "설정 '음성 명령' 탭", ("/마이크",)),
    Command("/hotkey", "설정 '단축키' 탭", ("/단축키",)),
    # ── 창 ──
    Command("/hide", "방부 숨기기 (트레이 아이콘으로 다시 보기)", ("/숨기기",)),
    Command("/quit", "방부 종료", ("/종료",)),
    # ── 개발자 모드 ──
    Command("/notice", "먼저 말 걸기 시험 (지금 기분으로 인사)", ("/인사",), dev=True),
    Command("/state", "방부 내부 상태 수치 보기", ("/상태",), dev=True),
    Command("/energy", "에너지 보기·직접 맞추기", ("/에너지",), dev=True,
            usage="/energy · /energy charge 50%"),
    Command("/debug", "말풍선에 사용한 도구·오류 원문 표시 켜기·끄기", ("/디버그",), dev=True),
)

_BY_NAME: dict[str, Command] = {}
for _c in CATALOG:
    for _n in (_c.name, *_c.aliases):
        _BY_NAME[_n.lower()] = _c


def find(word: str) -> Command | None:
    """'/dnd'나 '/방해금지'처럼 이름이나 별칭으로 명령을 찾는다."""
    return _BY_NAME.get((word or "").strip().lower())


def canonical(text: str) -> str:
    """첫 낱말이 별칭이면 원래 이름으로 바꾼다. '/방해금지' → '/dnd', '/알림 취소 1' → '/reminders 취소 1'."""
    text = (text or "").strip()
    if not text.startswith("/"):
        return text
    first, _, rest = text.partition(" ")
    cmd = find(first)
    if cmd is None:
        return text
    return f"{cmd.name} {rest.strip()}".strip()


def is_dev_command(text: str) -> bool:
    cmd = find((text or "").strip().split(" ")[0]) if (text or "").strip() else None
    return bool(cmd and cmd.dev)


def visible(dev_mode: bool) -> list[Command]:
    return [c for c in CATALOG if dev_mode or not c.dev]


def completions(dev_mode: bool) -> list[tuple[str, str]]:
    """자동완성 항목: (입력될 글, 목록에 보일 글). 별칭도 따로 한 줄씩."""
    rows: list[tuple[str, str]] = []
    for c in visible(dev_mode):
        tag = "  [개발자]" if c.dev else ""
        rows.append((c.name, f"{c.name}   {c.desc}{tag}"))
        for a in c.aliases:
            if a.startswith("/") and not a.isascii():          # 한국어 별칭만 목록에 (영어 별칭은 숨김)
                rows.append((a, f"{a}   {c.desc} (= {c.name}){tag}"))
    return rows


def needs_args(dev_mode: bool) -> set[str]:
    """목록에서 골랐을 때 바로 실행하지 않고 인자를 더 쓰게 할 명령 (이름·별칭 모두)."""
    out: set[str] = set()
    for c in visible(dev_mode):
        if c.usage:
            out.update((c.name, *c.aliases))
    return out


def suggest(word: str, dev_mode: bool) -> list[Command]:
    """입력한 낱말로 시작하는 명령들 (이름·별칭). 모르는 명령일 때 '혹시 이거?'에 씀."""
    w = (word or "").strip().lower()
    if not w.startswith("/") or len(w) < 2:
        return []
    out = []
    for c in visible(dev_mode):
        if any(n.lower().startswith(w) for n in (c.name, *c.aliases)):
            out.append(c)
    return out


def help_text(dev_mode: bool) -> str:
    lines = ["명령어 ('/'를 치면 목록이 떠요. 대부분 말로 해도 돼요)"]
    section = None
    for c in visible(dev_mode):
        cur = "개발자 모드" if c.dev else ""
        if cur != section and cur:
            lines.append("")
            lines.append(f"[{cur}]")
        section = cur
        names = " · ".join([c.name] + [a for a in c.aliases if not a.isascii()])
        lines.append(f"  {names}  —  {c.desc}")
        if c.usage:
            lines.append(f"      예: {c.usage}")
    if not dev_mode:
        lines.append("")
        lines.append("시험용 명령은 설정 '일반' 탭의 '개발자 모드'를 켜면 보여요.")
    return "\n".join(lines)


def unknown_text(text: str, dev_mode: bool) -> str:
    word = (text or "").strip().split(" ")[0]
    cmd = find(word)
    if cmd is not None and cmd.dev and not dev_mode:
        return (f"{cmd.name}은(는) 개발자 모드에서 쓰는 시험용 명령이에요. "
                "설정 '일반' 탭에서 '개발자 모드'를 켜면 쓸 수 있어요.")
    near = suggest(word[:2], dev_mode)[:4] if len(word) >= 2 else []
    hint = ("\n혹시 이걸 찾았나요? " + ", ".join(c.name for c in near)) if near else ""
    return f"'{word}'은(는) 모르는 명령이에요. '/'를 치면 쓸 수 있는 명령이 떠요.{hint}"
