"""날짜가 있는 기억 알림: 생일·기념일·모임·여행·면접처럼 '날짜가 정해진 일'을 그날(과 전날) 먼저 알려 준다.

어디서 찾나
- '사실' (기억 탭 위쪽): 항목 이름이나 내용에 생일·기념일·여행 같은 말이 있고, 내용에 날짜가 있는 것.
  예) 생일: 12월 8일 / 엄마 생일: 3/14 / 결혼기념일: 2020-05-23
- '일' (기억 탭 아래쪽): "이거 기억해줘"로 저장된 문장 중 날짜와 일정 낱말이 함께 있는 것.
  예) 주인이 1월 5일에 제주도 여행을 간다 / 12월 20일 대학 동기 모임 / 주인이 내일 면접을 본다고 했다
- '사실'은 주인이 골라 둔 정보라 날짜만 있으면 알린다 (예: 금식 일정: 2026-12-03 오후 4시부터).
- '일'은 날짜와 일정 낱말(생일·모임·여행·면접·일정·금식·검진 …)이 함께 있어야 알린다 (다 알려 주면 복잡해지니까).
- 시각(오후 4시, 19:30)이 있으면 당일 아침 알림에 더해 한 시간 전에 '곧이에요!'로 한 번 더. 이미 시작한 일은 알리지 않음.

언제 알리나
- 생일·기념일은 해마다. 주인 본인 생일은 당일만 ("생일 축하해요!"), 다른 사람 것은 전날(선물 준비)과 당일.
- 모임·여행·면접 같은 일은 한 번만: 전날과 당일. '내일·모레'는 그 기억을 저장한 날 기준.
- 연도가 없으면 저장한 날 이후 가장 가까운 그날로 본다 (12월에 말한 '1월 5일'은 다음 해).
  저장하기 두 달 안쪽의 지난 날짜('12월 1일에 다녀왔다')는 이미 지난 일이라 알리지 않는다.
- 음력은 양력으로 바꿀 수 없어서 건너뛴다.
- 같은 날짜·같은 종류는 한 번만 (사실과 일에 같은 생일이 있어도). 1년에 몇 번 없는 일이라 하루 알림 횟수에 넣지 않는다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Callable, Iterable

from logic_core.triggers import Notice

# 종류 → 낱말 (앞에 있는 종류가 먼저 잡힘)
CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("birthday", ("생일", "생신", "탄생일", "돌잔치")),
    ("anniversary", ("기념일", "결혼기념", "주년")),
    ("trip", ("여행", "출장", "휴가", "캠핑", "비행기")),
    ("challenge", ("면접", "시험", "발표", "자격증", "마감", "입사", "첫 출근", "첫출근")),
    ("gathering", ("모임", "약속", "회식", "파티", "결혼식", "동창회", "데이트", "콘서트", "공연", "행사", "축제",
                   "만나기로", "만나기", "미팅", "회의", "이사", "병원 예약", "예약")),
    # 그 밖에 '정해진 날에 할 일'을 뜻하는 말 (금식, 검진, 납부 …)
    ("general", ("일정", "예정", "계획", "금식", "검진", "건강검진", "수술", "진료", "치과", "병원", "납부", "마감일",
                 "신청", "접수", "제출", "계약", "디데이", "d-day", "D-day", "할 일", "잊지 말")),
]
YEARLY = {"birthday", "anniversary"}
PAST_DAYS = 60       # 연도 없는 날짜가 저장한 날보다 이만큼 안쪽으로 앞이면 '지난 일'로 봄
OWNER_KEYS = {"생일", "내생일", "주인생일", "생년월일", "나의생일", "제생일"}
OWNER_TEXT = re.compile(r"(?:^|\s)(?:내|제|나의|주인(?:님)?(?:의|이|은)?)\s*생일")

TAILS = {
    "birthday": ("선물이나 축하 메시지는 준비했어요?", "🎉 축하 연락 잊지 마세요!"),
    "anniversary": ("선물이나 축하 메시지는 준비했어요?", "🎉 오늘 축하해요!"),
    "trip": ("짐은 다 챙겼어요?", "조심히 잘 다녀와요!"),
    "challenge": ("긴장되죠? 오늘은 일찍 푹 자요.", "응원할게요! 잘할 수 있어요!"),
    "gathering": ("시간이랑 장소 한 번 확인해 봐요.", "즐거운 시간 보내요!"),
    "general": ("잊지 않게 미리 알려 드려요.", "잊지 마세요!"),
}

_ISO = re.compile(r"(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})")
_KOREAN = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_SHORT = re.compile(r"(?<![\d.,])(\d{1,2})\s*[/.]\s*(\d{1,2})(?![\d.,%])")
_TIME = re.compile(r"(오전|오후|아침|저녁|밤|낮)?\s*(\d{1,2})\s*시\s*(?:(\d{1,2})\s*분|(반))?|(?<!\d)(\d{1,2}):(\d{2})(?!\d)")
SOON = timedelta(hours=1)          # 시각이 있으면 이만큼 전에 한 번 더 알림
_RELATIVE = re.compile(r"(내일|모레)")      # '오늘'은 대개 이미 지난 일을 말할 때라 뺌


@dataclass(frozen=True)
class DateRef:
    month: int
    day: int
    year: int | None = None


def _valid(month: int, day: int) -> bool:
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return False
    try:
        date(2024, month, day)                     # 윤년으로 검사 (2월 29일 허용)
    except ValueError:
        return False
    return True


def parse_date(text: str, base: date | None = None) -> DateRef | None:
    """'12월 8일', '1995-12-08', '12/8', (base가 있으면) '내일·모레' → DateRef. 음력이거나 못 읽으면 None."""
    if "음력" in text:
        return None
    m = _ISO.search(text)
    if m and _valid(int(m.group(2)), int(m.group(3))):
        return DateRef(int(m.group(2)), int(m.group(3)), int(m.group(1)))
    for pattern in (_KOREAN, _SHORT):
        m = pattern.search(text)
        if m and _valid(int(m.group(1)), int(m.group(2))):
            return DateRef(int(m.group(1)), int(m.group(2)))
    if base is not None:
        m = _RELATIVE.search(text)
        if m:
            d = base + timedelta(days={"내일": 1, "모레": 2}[m.group(1)])
            return DateRef(d.month, d.day, d.year)
    return None


def parse_time(text: str) -> tuple[int, int] | None:
    """'오후 4시', '저녁 7시 반', '16:30' → (16, 0) 등. 없으면 None."""
    m = _TIME.search(text)
    if not m:
        return None
    if m.group(5):
        h, mi = int(m.group(5)), int(m.group(6))
    else:
        h = int(m.group(2))
        mi = int(m.group(3)) if m.group(3) else (30 if m.group(4) else 0)
        if m.group(1) in ("오후", "저녁", "밤") and h < 12:
            h += 12
        elif m.group(1) == "낮" and h < 6:
            h += 12
    return (h, mi) if 0 <= h <= 23 and 0 <= mi <= 59 else None


def parse_month_day(text: str) -> tuple[int, int] | None:
    ref = parse_date(text)
    return (ref.month, ref.day) if ref else None


def category_of(text: str) -> str | None:
    for name, words in CATEGORIES:
        if any(w in text for w in words):
            return name
    return None


def on_year(month: int, day: int, year: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:                             # 2월 29일 → 평년에는 2월 28일
        return date(year, 2, 28)


@dataclass(frozen=True)
class Event:
    source: str          # 알림 id에 쓰는 출처 (사실 항목 이름 또는 일 id)
    what: str            # 알림에 보여 줄 말 ('엄마 생일' 또는 일 문장)
    category: str
    ref: DateRef
    owner: bool          # 주인 본인 생일
    saved: date | None   # 저장한 날 (일만; 연도 없는 한 번짜리 일의 날짜를 정할 때)
    from_fact: bool
    at: tuple[int, int] | None = None    # 시각이 있으면 (시, 분) → 한 시간 전에 한 번 더

    def when(self, around: date) -> list[date]:
        """around 근처(올해·다음 해)에 이 일이 있는 날."""
        if self.category in YEARLY:
            return [on_year(self.ref.month, self.ref.day, y) for y in (around.year, around.year + 1)]
        if self.ref.year:
            return [on_year(self.ref.month, self.ref.day, self.ref.year)]
        base = self.saved or around
        d = on_year(self.ref.month, self.ref.day, base.year)
        if d >= base:
            return [d]
        if (base - d).days <= PAST_DAYS:          # 저장하기 조금 전 날짜 = 이미 지난 일 ("12월 1일에 다녀왔다")
            return []
        return [on_year(self.ref.month, self.ref.day, base.year + 1)]   # 12월에 말한 '1월 5일' = 다음 해


def _clip(text: str, n: int = 80) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n] + "…"


def find_events(facts: dict[str, str], episodes: Iterable[tuple[str, str, datetime]] = ()) -> list[Event]:
    """facts: {항목: 내용}, episodes: [(id, 문장, 저장한 시각)] → 날짜와 일정 낱말이 함께 있는 것만."""
    out: list[Event] = []
    for key, value in facts.items():
        name, value = key.strip(), str(value)
        ref = parse_date(value)
        if not ref:
            continue
        # 사실은 주인이 고른 정보라, 날짜만 있으면 일정 낱말이 없어도 알림 ('일'은 낱말이 꼭 있어야 함)
        cat = category_of(name) or category_of(value) or "general"
        owner = cat == "birthday" and name.replace(" ", "") in OWNER_KEYS
        what = name if cat in YEARLY else _clip(f"{name} — {value}")
        at = None if cat in YEARLY else parse_time(value)
        out.append(Event(f"fact:{name}", what, cat, ref, owner, None, True, at))
    for ep_id, text, saved in episodes:
        cat = category_of(text)
        if not cat:
            continue
        ref = parse_date(text, saved.date() if saved else None)
        if ref:
            owner = cat == "birthday" and bool(OWNER_TEXT.search(" " + text))
            at = None if cat in YEARLY else parse_time(text)
            out.append(Event(f"ep:{ep_id}", _clip(text), cat, ref, owner, saved.date() if saved else None, False, at))
    return out


def _same(a: Event, b: Event) -> bool:
    """사실과 일에 같은 일이 따로 저장된 경우 (예: 사실 '엄마 생일: 3/14' + 일 '엄마 생일은 3월 14일')."""
    if a.category != b.category:
        return False
    if a.owner or b.owner:
        return a.owner and b.owner
    return a.what.replace(" ", "") in b.what.replace(" ", "") or b.what.replace(" ", "") in a.what.replace(" ", "")


def notices_for(events: list[Event], now: datetime | date) -> list[Notice]:
    if isinstance(now, datetime):
        today, clock = now.date(), now
    else:
        today, clock = now, None
    tomorrow = today + timedelta(days=1)
    kept: list[tuple[date, Event]] = []
    notices = []
    for ev in sorted(events, key=lambda e: not e.from_fact):     # 사실이 먼저 (이름이 더 깔끔)
        for day in ev.when(today):
            if day == today:
                stage = "d0"
            elif day == tomorrow and not ev.owner:
                stage = "d1"
            else:
                continue
            if any(d == day and _same(k, ev) for d, k in kept):
                continue
            kept.append((day, ev))
            if stage == "d0" and ev.at and clock is not None:
                start = datetime.combine(day, datetime.min.time()).replace(hour=ev.at[0], minute=ev.at[1])
                if clock >= start:
                    continue                          # 이미 시작한 일은 당일 알림도 하지 않음
                if start - SOON <= clock:
                    notices.append(_soon(ev, start))
                    continue
            notices.append(_notice(ev, day, stage))
    return notices


def _hm(h: int, m: int) -> str:
    ampm = "오전" if h < 12 else "오후"
    h12 = h if 1 <= h <= 12 else (h - 12 if h > 12 else 12)
    return f"{ampm} {h12}시" + (f" {m}분" if m else "")


def _soon(ev: Event, start: datetime) -> Notice:
    return Notice(id=f"event:{ev.source}:{start.date().isoformat()}:soon",
                  text=f"곧이에요! {_hm(*ev.at)}에 기억해 둔 일이 있어요: {ev.what}",
                  emotion="excited", priority="warn", counts=False)


def _notice(ev: Event, day: date, stage: str) -> Notice:
    d1_tail, d0_tail = TAILS[ev.category]
    if ev.owner:
        text, emotion = "주인님, 생일 축하해요! 🎂 오늘은 제가 제일 먼저 축하하고 싶었어요. 행복한 하루 보내요!", "excited"
    elif ev.from_fact and ev.category in YEARLY:
        label = ev.what.replace("주인", "").strip() or ev.what
        text = (f"내일은 {label}이에요. {d1_tail}" if stage == "d1" else f"오늘은 {label}이에요! {d0_tail}")
        emotion = "happy" if stage == "d1" else "excited"
    else:
        when = f" {_hm(*ev.at)}" if ev.at else ""
        text = (f"내일({day.month}월 {day.day}일{when}) 기억해 둔 일이 있어요: {ev.what} {d1_tail}" if stage == "d1"
                else f"오늘{when} 기억해 둔 일이 있어요: {ev.what} {d0_tail}")
        emotion = "happy" if stage == "d1" else "excited"
    return Notice(id=f"event:{ev.source}:{day.isoformat()}:{stage}", text=text, emotion=emotion,
                  priority="warn", counts=False)


class AnniversaryTrigger:
    def __init__(self, get_facts: Callable[[], dict[str, str]],
                 get_episodes: Callable[[], list[tuple[str, str, datetime]]] = lambda: []):
        """지금 기억에서 바로 읽음 → 기억 탭에서 고치거나 '기억해줘'로 새로 저장하면 바로 반영."""
        self.get_facts = get_facts
        self.get_episodes = get_episodes

    def check(self, now: datetime) -> list[Notice]:
        return notices_for(find_events(self.get_facts(), self.get_episodes()), now)


# 예전 이름 (테스트·호환용)
def find_anniversaries(facts: dict[str, str]) -> list[Event]:
    return [e for e in find_events(facts) if e.category in YEARLY]
