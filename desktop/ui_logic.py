"""상주 앱에서 Qt와 상관없는 로직 (테스트하기 쉽게 따로 분리).

- 감정 → 캐릭터 그림 파일 찾기
- 말풍선을 몇 초 동안 띄울지
- 말풍선 HTML 만들기
- 창 위치 저장/불러오기 (화면 밖이면 버림)
"""

from __future__ import annotations

import html
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from desktop import theme
from logic_core.paths import resource

ASSET_DIR = resource("assets", "character")   # 기본 그림 (.exe에서는 묶인 리소스 폴더)
CUSTOM_DIR = Path("data/appearance")     # 사용자가 고른 그림 (설정 창 '외형' 탭)
# 같은 폴더에 같은 감정 그림이 여러 개면 앞쪽 확장자를 씀
IMAGE_EXTS = (".gif", ".png", ".jpg", ".jpeg", ".svg")
FALLBACK_EMOTION = "neutral"


def find_character_image(emotion: str, folders: Path | tuple[Path, ...] = (CUSTOM_DIR, ASSET_DIR)) -> Path | None:
    """감정에 맞는 그림을 찾는다.

    순서: 사용자 그림(그 감정) → 사용자 neutral → 기본 그림(그 감정) → 기본 neutral → 없으면 None
    사용자가 neutral만 바꿔도 모든 표정이 그 그림으로 나와서, 기본 캐릭터와 섞여 보이지 않는다."""
    if isinstance(folders, Path):
        folders = (folders,)
    for folder in folders:
        for name in (emotion, FALLBACK_EMOTION):
            for ext in IMAGE_EXTS:
                path = folder / f"{name}{ext}"
                if path.exists():
                    return path
    return None


def bubble_duration_ms(text: str, minimum: int = 4000, maximum: int = 15000) -> int:
    """글자 수에 맞춰 말풍선 표시 시간을 정한다 (한 글자당 약 0.12초)."""
    return max(minimum, min(maximum, 2500 + len(text) * 120))


def bubble_html(speech: str, subtitle: str) -> str:
    from desktop import theme
    t = theme.current()
    sub = html.escape(subtitle).replace("\n", "<br>")   # 여러 줄 뜻이 한 줄로 뭉치지 않게
    if not speech:
        return sub
    sp = html.escape(speech)
    if t.id == "retro":
        return (
            f"<p style='{t.speech_tag} margin:0 0 7px 0; line-height:115%;'>{sp}</p>"
            f"<p style='margin:0; color:{t.bubble_sub}; font-weight:600; line-height:110%;'>{sub}</p>"
        )
    return f"<b>{sp}</b><br><span style='color:{t.bubble_sub}'>{sub}</span>"


def notice_html(text: str) -> str:
    th = theme.current()
    body = html.escape(text).replace("\n", "<br>")
    if th.notice_mark_color:
        return (f"<span style='color:{th.notice_mark_color}; font-weight:900'>{th.notice_mark}</span> "
                f"<span style='color:{th.notice_text}'>{body}</span>")
    return f"<span style='color:{th.notice_text}'>{th.notice_mark} {body}</span>"


def needs_dialog(text: str, max_lines: int = 5, max_chars: int = 160) -> bool:
    """말풍선에 다 안 들어가는 긴 글(/memory, /tools, /help 결과 등)은 별도 창으로 보여 준다."""
    return text.count("\n") + 1 > max_lines or len(text) > max_chars


# ── 창 위치 ───────────────────────────────────────────────
@dataclass
class UiPrefs:
    x: int | None = None
    y: int | None = None

    @classmethod
    def load(cls, path: str | Path) -> UiPrefs:
        path = Path(path)
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(x=data.get("x"), y=data.get("y"))
        except (ValueError, OSError):
            return cls()

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self)), encoding="utf-8")


Rect = tuple[int, int, int, int]   # (x, y, 너비, 높이)


def valid_position(x: int | None, y: int | None, size: tuple[int, int], screens: list[Rect]) -> bool:
    """저장된 위치가 지금 연결된 화면 중 하나 안에 창의 절반 이상 걸쳐 있는지.
    (모니터를 떼어 냈을 때 방부가 화면 밖에서 사라지는 걸 막음)"""
    if x is None or y is None:
        return False
    w, h = size
    for sx, sy, sw, sh in screens:
        overlap_w = min(x + w, sx + sw) - max(x, sx)
        overlap_h = min(y + h, sy + sh) - max(y, sy)
        if overlap_w >= w / 2 and overlap_h >= h / 2:
            return True
    return False


def default_position(size: tuple[int, int], screen: Rect, margin: int = 16) -> tuple[int, int]:
    """기본 위치: 화면 오른쪽 아래 (작업 표시줄 위)."""
    sx, sy, sw, sh = screen
    w, h = size
    return sx + sw - w - margin, sy + sh - h - margin


# ── "설정창 켜줘" 알아듣기 ─────────────────────────────────
# LLM을 거치지 않고 바로 처리한다. API 키가 잘못됐을 때도 설정 창은 열려야 하기 때문.
# 여기서 못 알아들은 표현은 LLM이 open_settings 도구로 처리한다.

TAB_API = "API 키"
TAB_CHARACTER = "캐릭터"
TAB_APPEARANCE = "외형"
TAB_APPS = "앱"
TAB_WEB = "웹·문서"
TAB_SECURITY = "보안"
TAB_CLEANUP = "청소"
TAB_RAG = "문서 검색"
TAB_GENERAL = "일반"
TAB_VOICE = "목소리"
TAB_LISTEN = "음성 명령"
TAB_MCP = "MCP"
TAB_MEMORY = "기억"
TAB_HOTKEY = "단축키"

# 메뉴 '빠른 부탁': (메뉴 이름, 방부에게 보낼 말) — 입력창에 친 것과 똑같이 처리됨
QUICK_ACTIONS = [
    ("복사한 글 요약", "복사해 둔 글을 핵심만 3~5줄로 요약해줘."),
    ("복사한 글 번역", "복사해 둔 글을 번역해줘. 한국어면 영어로, 다른 말이면 한국어로. 번역문은 클립보드에도 넣어줘."),
    ("복사한 글 다듬기", "복사해 둔 글을 뜻은 그대로 두고 자연스럽게 다듬어서 클립보드에 넣어줘. 무엇을 고쳤는지 짧게 알려줘."),
    ("지금 보는 페이지 요약", "지금 보던 웹 페이지를 핵심만 요약해줘."),
]
# 전역 단축키 동작 → 방부에게 보낼 말 (나머지 동작은 app이 바로 처리)
HOTKEY_MESSAGES = {
    "summarize": QUICK_ACTIONS[0][1],
    "translate": QUICK_ACTIONS[1][1],
    "polish": QUICK_ACTIONS[2][1],
    "page": QUICK_ACTIONS[3][1],
    "screen": "이 화면 뭐야? 보던 창을 보고 무엇인지 짧게 설명해줘.",
}

SETTINGS_COMMANDS = {"/option", "/options", "/setting", "/settings", "/설정", "/옵션"}
TAB_COMMANDS = {"/apps": TAB_APPS, "/앱": TAB_APPS, "/web": TAB_WEB, "/sites": TAB_WEB, "/security": TAB_SECURITY, "/clean": TAB_CLEANUP, "/docs": TAB_RAG, "/general": TAB_GENERAL, "/voice": TAB_VOICE, "/tts": TAB_VOICE, "/mic": TAB_LISTEN, "/mcp": TAB_MCP, "/memory": TAB_MEMORY, "/기억": TAB_MEMORY, "/hotkey": TAB_HOTKEY, "/hotkeys": TAB_HOTKEY, "/keys": TAB_HOTKEY, "/단축키": TAB_HOTKEY}   # 특정 탭을 바로 여는 명령

_SETTINGS_NOUN = r"(?:환경\s*설정|설정|옵션|세팅|option|options|setting|settings)"
_SETTINGS_PLACE = r"(?:\s*(?:창|화면|메뉴|탭|페이지))?"
_OPEN_VERB = r"(?:열|켜|띄|보여|들어가|불러|open|show)"
_SETTINGS_PATTERN = re.compile(
    rf"{_SETTINGS_NOUN}{_SETTINGS_PLACE}\s*(?:을|를|좀|창)?\s*(?:좀\s*)?{_OPEN_VERB}"
    rf"|\b(?:open|show)\s+(?:the\s+)?(?:option|options|setting|settings)\b",
    re.IGNORECASE,
)

# 특정 탭을 바로 여는 말: "말투 고양이로 바꿔줘", "외형 바꾸고 싶어", "API 키 변경할래"
_CHANGE_VERB = r"(?:바꾸|바꿔|바꿀|변경|설정|고치|고쳐|등록|열|켜|띄|보여|줄여|줄이|키워|키우|높여|낮춰)"
_TAB_NOUNS = [
    (TAB_HOTKEY, r"(?:단축\s*키|핫\s*키|hot\s*key|전역\s*키)"),
    (TAB_MEMORY, r"(?:기억\s*(?:목록|관리|탭|설정)|기억\s*창)"),
    (TAB_MCP, r"(?:mcp|엠씨피|도구\s*서버)"),
    # 음성 명령 탭: "호출어 바꿔줘", "음성 명령 설정 열어줘", "마이크 설정 열어줘"
    (TAB_LISTEN, r"(?:호출어|부르는\s*이름|음성\s*(?:명령|인식)|마이크|음성\s*호출)"),
    # 목소리(TTS) 탭: "음성 설정 열어줘", "소리 크기 바꿔줘", "목소리 크기 줄여줘" ('목소리 바꿔줘'는 말소리라 캐릭터 탭)
    (TAB_VOICE, r"(?:음성|tts|볼륨|소리\s*크기|목소리\s*(?:크기|볼륨|높이|빠르기|설정))"),
    (TAB_APPEARANCE, r"(?:외형|겉모습|스킨|캐릭터\s*(?:그림|이미지|모습))"),
    (TAB_CHARACTER, r"(?:목소리|말투|말소리|울음소리|캐릭터|성격)"),
    (TAB_API, r"(?:api\s*키|api\s*key|에이피아이\s*키)"),
]
_TAB_PATTERNS = [
    (tab, re.compile(rf"{noun}\S*(?:\s+\S+){{0,2}}?\s*{_CHANGE_VERB}", re.IGNORECASE))
    for tab, noun in _TAB_NOUNS
]
# 웹·문서 탭: "즐겨찾기 등록해줘", "문서 폴더 바꿀래", "즐겨찾기 목록 보여줘"
# ('즐겨찾기에 있는 유튜브 열어줘'는 사이트를, '문서 폴더 열어줘'는 폴더를 여는 말이므로 여기서 잡지 않음)
_WEB_NOUN = r"(?:즐겨\s*찾기|북마크|사이트\s*목록|문서\s*폴더|저장\s*폴더|기본\s*브라우저|브라우저\s*설정)"
_TAB_PATTERNS.append((TAB_WEB, re.compile(
    rf"{_WEB_NOUN}\S*\s*(?:좀\s*)?(?:바꾸|바꿔|바꿀|변경|등록|추가|관리|설정|고치|고쳐)"
    r"|(?:즐겨\s*찾기|북마크|사이트\s*목록|브라우저\s*설정)\s*(?:목록|창|설정)?\s*(?:좀\s*)?(?:열|켜|띄|보여)",
)))

# 보안 탭: "보안 설정 열어줘", "감시 폴더 바꿀래", "보안 감시 켜줘"
# ('보안 확인해줘'는 결과를 묻는 말이라 방부(LLM)가 security_report로 대답함)
_TAB_PATTERNS.append((TAB_SECURITY, re.compile(
    r"(?:보안|감시)\s*(?:설정|탭|폴더|옵션)\S*\s*(?:좀\s*)?(?:열|켜|띄|보여|바꾸|바꿔|바꿀|변경|추가)"
    r"|보안\s*감시\s*(?:를|좀)?\s*(?:켜|꺼|끄|설정)",
)))

# 청소 탭: "청소 설정 열어줘", "자동 청소 설정 바꿀래" ('임시 파일 정리해줘'는 방부가 직접 정리)
_TAB_PATTERNS.append((TAB_CLEANUP, re.compile(
    r"(?:자동\s*)?(?:청소|정리)\s*(?:설정|탭|옵션|주기)\S*\s*(?:좀\s*)?(?:열|켜|띄|보여|바꾸|바꿔|바꿀|변경)",
)))

# 문서 검색 탭: "문서 검색 설정 열어줘", "자료 폴더 추가할래" ('문서에서 ○○ 찾아줘'는 방부가 직접 검색)
_TAB_PATTERNS.append((TAB_RAG, re.compile(
    r"(?:문서\s*검색|자료\s*검색|자료\s*폴더|검색\s*폴더|rag)\s*(?:설정|탭|폴더|옵션)?\S*\s*(?:좀\s*)?"
    r"(?:열|켜|띄|보여|바꾸|바꿔|바꿀|변경|추가|등록)",
    re.IGNORECASE,
)))

# 일반 탭: "모델 바꾸고 싶어", "예산 설정 열어줘", "조용한 시간 바꿀래", "알림 규칙 바꿔줘"
# ('이번 달 비용 얼마야?'는 방부가 usage_report로 바로 대답)
_TAB_PATTERNS.append((TAB_GENERAL, re.compile(
    r"(?:모델|예산|조용한\s*시간|알림\s*(?:규칙|횟수|설정)|시작\s*시\s*자동\s*실행|일반\s*설정)\S*\s*(?:좀\s*)?"
    r"(?:바꾸|바꿔|바꿀|변경|설정|열|켜|띄|보여|정할|정해|늘려|줄여)",
)))

# 앱 탭: "앱 등록해줘", "프로그램 추가하고 싶어", "앱 목록 보여줘"
# ('메모장 앱 켜줘'는 앱 실행이므로 '등록·추가·목록·관리'가 꼭 붙어야 함)
_TAB_PATTERNS.append((TAB_APPS, re.compile(
    r"(?:앱|어플|프로그램)\s*(?:목록|등록|추가|관리)\S*\s*(?:좀\s*)?(?:해|하|할|열|켜|띄|보여|싶)",
)))


_VOICE_TOGGLE = re.compile(r"^(?:목소리|소리|음성|tts)\s*(?:를|좀)?\s*(?:좀\s*)?(켜|꺼|끄|켤|끌)", re.IGNORECASE)


def voice_toggle(text: str) -> bool | None:
    """'목소리 켜줘' → True, '소리 꺼줘' → False, 그 밖에는 None (LLM을 거치지 않고 바로 처리)."""
    m = _VOICE_TOGGLE.match(text.strip())
    if not m:
        return None
    return m.group(1) in ("켜", "켤")


# 놀아주기·간식: 말로만 처리하지 않고 놀이 창을 엶 (LLM을 거치지 않아 비용 없음)
PLAY_COMMANDS = {"/play": "가위바위보", "/놀자": "가위바위보", "/game": "가위바위보", "/snack": "간식", "/간식": "간식"}
_PLAY_PATTERNS = [
    ("간식", re.compile(r"(?:간식|쿠키|우유|케이크|별사탕|사탕)\s*(?:을|를|이|하나|좀)?\s*(?:줄게|줄까|먹을래|먹자|먹어|먹을\s*래|사\s*줄게)")),
    ("가위바위보", re.compile(r"가위\s*바위\s*보")),
    ("반응속도", re.compile(r"반응\s*속도")),
    ("숫자 맞히기", re.compile(r"(?:업\s*다운|숫자\s*맞히기|숫자\s*맞추기)")),
    ("가위바위보", re.compile(r"(?:놀아\s*줄게|놀아\s*줘|놀자|게임\s*(?:하자|할래|할까|해\s*줘)|미니\s*게임)")),
]


def wants_play(text: str) -> str | None:
    """'/play', '놀자', '간식 줄게', '가위바위보 하자' → 놀이 창의 탭 이름. 아니면 None."""
    t = text.strip()
    if not t:
        return None
    first = t.split()[0].lower()
    if first in PLAY_COMMANDS:
        return PLAY_COMMANDS[first]
    for tab, pattern in _PLAY_PATTERNS:
        if pattern.search(t):
            return tab
    return None


QUIT_COMMANDS = {"/quit", "/exit", "/종료"}
_QUIT = re.compile(r"^(?:방부\S*\s*)?(?:이제\s*)?(?:그만\s*)?(?:종료|프로그램\s*종료)\s*(?:해|하자|할게|할래|해\s*줘|해\s*주세요|해\s*줄래|시켜\s*줘?|해도\s*돼)?\s*요?\s*[.!?~]*$"
                   r"|^방부\S*\s*(?:이제\s*)?(?:그만\s*)?(?:좀\s*)?(?:꺼|끄)\S*(?:\s+(?:돼|도\s*돼|줘|줘요|주세요|줄래))?\s*[.!?~]*$")


def wants_quit(text: str) -> bool:
    """'/quit', '종료해줘', '방부 꺼줘' → 인사하고 종료 ('목소리 꺼줘', '모니터 꺼줘'는 아님)."""
    t = text.strip()
    return bool(t) and (t.split()[0].lower() in QUIT_COMMANDS or bool(_QUIT.match(t)))


CHAT_LOG_COMMANDS = {"/log", "/로그", "/대화", "/history"}
_CHAT_LOG = re.compile(r"(?:대화|채팅|말한)\s*(?:기록|로그|내역)\s*(?:창)?\s*(?:을|를|좀)?\s*(?:좀\s*)?(?:열|켜|띄|보여)")


def wants_chat_log(text: str) -> bool:
    """'/log', '대화 기록 보여줘', '대화 로그 열어줘' → 대화 기록 창 (LLM을 거치지 않음)."""
    t = text.strip()
    if not t:
        return False
    return t.split()[0].lower() in CHAT_LOG_COMMANDS or bool(_CHAT_LOG.search(t))


def settings_target(text: str) -> str | None:
    """설정 창을 열라는 말이면 열 탭 이름을, 탭이 정해지지 않았으면 ""를, 아니면 None을 돌려준다."""
    t = text.strip()
    if not t:
        return None
    first = t.split()[0].lower()
    if first in TAB_COMMANDS:
        return TAB_COMMANDS[first]
    for tab, pattern in _TAB_PATTERNS:
        if pattern.search(t):
            return tab
    if first in SETTINGS_COMMANDS or _SETTINGS_PATTERN.search(t):
        return ""
    return None


def wants_settings(text: str) -> bool:
    """'설정창 켜줘', '옵션 열어 줘', '말투 바꿔줘', 'open settings' 같은 말인지."""
    return settings_target(text) is not None


# ── 입력 기록 (↑/↓로 예전에 한 말 다시 부르기) ─────────────
class InputHistory:
    """PowerShell처럼 ↑로 이전 입력, ↓로 다음 입력을 불러온다.

    - 쓰던 중에 ↑를 누르면 쓰던 글을 기억해 두고, ↓로 끝까지 내려오면 다시 돌려준다.
    - 바로 앞과 같은 말은 한 번만 기록한다.
    - data/input_history.json에 저장해서 껐다 켜도 유지된다 (최근 max_items개).
    """

    def __init__(self, path: str | Path | None = "data/input_history.json", max_items: int = 100):
        self.path = Path(path) if path else None
        self.max_items = max_items
        self.items: list[str] = self._load()
        self._index: int | None = None   # None = 기록을 둘러보는 중이 아님
        self._draft = ""

    def add(self, text: str) -> None:
        text = text.strip()
        self.reset()
        if not text or (self.items and self.items[-1] == text):
            return
        self.items.append(text)
        self.items = self.items[-self.max_items:]
        self._save()

    def previous(self, current: str) -> str:
        """↑: 한 칸 이전 입력. 더 이전이 없으면 가장 오래된 입력에 머문다."""
        if not self.items:
            return current
        if self._index is None:
            self._draft = current
            self._index = len(self.items)
        self._index = max(0, self._index - 1)
        return self.items[self._index]

    def next(self, current: str) -> str:
        """↓: 한 칸 다음 입력. 가장 최근을 지나면 쓰던 글로 돌아온다."""
        if self._index is None:
            return current
        self._index += 1
        if self._index >= len(self.items):
            self._index = None
            return self._draft
        return self.items[self._index]

    def reset(self) -> None:
        self._index = None
        self._draft = ""

    def _load(self) -> list[str]:
        if not self.path or not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [str(x) for x in data][-self.max_items:] if isinstance(data, list) else []
        except (ValueError, OSError):
            return []

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.items, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass   # 기록 저장 실패는 대화에 영향 없음


def sources_line(sources: list[dict], limit: int = 3) -> str:
    """말풍선 아래 출처 한 줄: '출처: a.com · b.co.kr (+2)'. 전체 주소는 대화 기록에."""
    from urllib.parse import urlsplit
    domains: list[str] = []
    for s in sources:
        host = (urlsplit(s.get("url", "")).hostname or "").removeprefix("www.")
        if host and host not in domains:
            domains.append(host)
    if not domains:
        return ""
    more = f" (+{len(domains) - limit})" if len(domains) > limit else ""
    return "출처: " + " · ".join(domains[:limit]) + more


BUBBLE_MAX_CHARS = 100   # 말풍선에 안내 한 줄까지 넉넉히 들어가는 정도 (넘치면 아래가 잘려 보임)


def fit_bubble(text: str, limit: int = BUBBLE_MAX_CHARS, has_sources: bool = False) -> str:
    """긴 대답은 문장 끝에서 끊고 안내 한 줄을 붙인다 (전체 글과 출처는 대화 기록에 그대로 남음)."""
    text = text.strip()
    if len(text) <= limit:
        return text
    head = text[:limit]
    cut = max(head.rfind(m) for m in (". ", "요. ", "다. ", "! ", "? ", "\n"))
    if cut >= limit // 2:
        head = head[:cut + 1]
    hint = "(전체·출처는 대화 기록에서 볼 수 있어요)" if has_sources else "(전체는 대화 기록에서 볼 수 있어요)"
    return head.rstrip() + " …\n" + hint


# ── 대화 기록 창의 여러 줄 입력칸 ──────────────────────────
COMPOSE_MIN_LINES = 2
COMPOSE_MAX_LINES = 8          # 이보다 길면 칸은 그대로, 안에서 스크롤
COMPOSE_PLACEHOLDER = "여기서도 말 걸 수 있어요 · Enter 보내기 · Shift+Enter 줄바꿈 (↑↓ 기록)"


def compose_height(lines: int, line_px: int, padding_px: int,
                   min_lines: int = COMPOSE_MIN_LINES, max_lines: int = COMPOSE_MAX_LINES) -> int:
    """입력칸 높이: 쓴 줄 수만큼 자라되 min~max 줄 사이로."""
    shown = min(max(lines, min_lines), max_lines)
    return shown * line_px + padding_px


def compose_history_key(text: str, cursor: int, up: bool) -> bool:
    """↑/↓로 예전 입력을 불러와도 되는지. 여러 줄을 쓰는 중엔 첫 줄에서 ↑, 마지막 줄에서 ↓일 때만
    (그 밖엔 줄 사이를 움직이는 평소 동작)."""
    cursor = max(0, min(cursor, len(text)))
    if up:
        return "\n" not in text[:cursor]
    return "\n" not in text[cursor:]


def compose_outgoing(text: str) -> str:
    """보낼 글 다듬기: 앞뒤 빈칸·빈 줄을 떼고, 줄 끝 공백을 지우고, 빈 줄은 두 개까지만."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").replace(" ", "\n").replace(" ", "\n").split("\n")]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return out.strip()


# ── 끌어다 놓은 파일 표시 ──────────────────────────────────
ATTACH_NAME_MAX = 24


def attach_label(names: list[str]) -> str:
    """'📎 회의록.pdf 외 2개'. 없으면 빈 글."""
    if not names:
        return ""
    first = names[0] if len(names[0]) <= ATTACH_NAME_MAX else names[0][:ATTACH_NAME_MAX - 1] + "…"
    return f"📎 {first}" + (f" 외 {len(names) - 1}개" if len(names) > 1 else "")


def attach_placeholder(names: list[str], default: str, short: bool = False) -> str:
    """파일을 붙였을 때 입력칸 안내 문구. short: 좁은 방부 대화창용."""
    if not names:
        return default
    if short:
        return f"{attach_label(names)} · 할 일 (빈 Enter: 요약)"
    return f"{attach_label(names)} · 할 일을 말해 주세요 (빈 Enter: 요약 · 빈 칸에서 Backspace: 빼기)"


def outgoing_text(text: str, has_attachments: bool) -> str | None:
    """보낼 말. 파일만 붙이고 빈 칸으로 Enter를 치면 '' (앱이 기본 부탁 '요약'으로 바꿈), 둘 다 없으면 None."""
    text = text.strip()
    if text:
        return text
    return "" if has_attachments else None


def qt_escape(text: str) -> str:
    """Qt 서식 라벨에 넣을 글자: <, >, & 만 바꿈. (따옴표를 &#x27;로 바꾸면 Qt가 그 글자를 그대로 보여 줌)"""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ── 한 번에 여러 개 허락받기: 목록 창에 보일 줄 ─────────────────
_MCP_ACTION = re.compile(r"^MCP 서버 '(?P<server>[^']*)'의 '(?P<tool>[^']*)' 도구를 쓸게요 — (?P<args>.*)$", re.S)
_MOVE_ARGS = re.compile(r"^source: (?P<src>.*), destination: (?P<dst>.*)$", re.S)
_PATH_ARGS = re.compile(r"^path: (?P<path>.*)$", re.S)
_WIN_PATH = re.compile(r"^[A-Za-z]:\\")
ACTION_NAMES = {"move_file": "옮기기", "create_directory": "폴더 만들기", "write_file": "파일 쓰기",
                "edit_file": "파일 고치기", "copy_file": "복사하기"}
MOVE_ARROW = "  →  "


def approval_rows(texts: list[str]) -> tuple[str, list[tuple[str, str]]]:
    """허락받을 문장들 → (기준 폴더, [(할 일, 대상)]). 경로는 기준 폴더 아래 부분만 보여 줘서 짧게."""
    import ntpath
    rows: list[tuple[str, str, list[str]]] = []
    for text in texts:
        m = _MCP_ACTION.match(text)
        if not m:
            rows.append(("", text, []))
            continue
        label, args = ACTION_NAMES.get(m["tool"], m["tool"]), m["args"].strip()
        if mv := _MOVE_ARGS.match(args):
            rows.append((label, "", [mv["src"].strip(), mv["dst"].strip()]))
        elif (p := _PATH_ARGS.match(args)) and "," not in p["path"]:
            rows.append((label, "", [p["path"].strip()]))
        else:
            rows.append((label, args, []))
    paths = [p for _l, _d, ps in rows for p in ps if _WIN_PATH.match(p)]
    root = ""
    if len(paths) >= 2:
        try:
            root = ntpath.commonpath(paths)
        except ValueError:          # 드라이브가 섞임
            root = ""
        if len(root) <= 3:          # 'C:\' 처럼 너무 짧으면 줄여도 소용없음
            root = ""

    def short(p: str) -> str:
        if root and p.lower().startswith(root.lower() + "\\"):
            return p[len(root) + 1:]
        return p

    out = [(label, detail if not ps else MOVE_ARROW.join(short(p) for p in ps)) for label, detail, ps in rows]
    return root, out
