"""일정·알림: "30분 뒤에 알려줘", "내일 오후 3시에 회의 알려줘", "매일 9시에 스트레칭 알려줘".

- 시간 해석은 LLM이 아니라 이 코드가 한다. LLM은 주인이 한 말("30분 뒤")을 그대로 넘기고,
  여기서 정확한 시각으로 바꿔서 되돌려 준다 → 시간 계산 실수가 없고 테스트할 수 있다.
- 주인이 직접 부탁한 알림이라, '먼저 말 걸기' 규칙(조용한 시간·방해 금지·하루 횟수)과 상관없이 제시간에 울린다.
- PC가 꺼져 있어서 놓친 알림은 켜졌을 때 '늦었지만' 하고 한 번 알린다. 반복 알림은 다음 시각으로 넘어간다.
- 기록은 data/reminders.json. 도구(작업자 스레드)와 타이머(화면 스레드)가 같이 쓰므로 잠금을 건다.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from logic_core.tools import Tool, ToolError

REPEATS = {"daily": "매일", "weekdays": "평일마다", "weekly": "매주"}
WEEKDAYS = "월화수목금토일"
LATE_GRACE = timedelta(minutes=2)       # 이보다 늦게 울리면 '늦었지만'
MAX_AHEAD = timedelta(days=366)
MAX_REMINDERS = 100


@dataclass
class Reminder:
    id: str
    message: str
    due: str                      # 다음에 울릴 시각 (ISO, 분 단위)
    repeat: str | None = None     # None / daily / weekdays / weekly
    created: str = ""

    @property
    def due_at(self) -> datetime:
        return datetime.fromisoformat(self.due)


@dataclass(frozen=True)
class DueReminder:
    reminder: Reminder
    scheduled: datetime           # 원래 울려야 했던 시각
    late: bool


# ── 시간 해석 ─────────────────────────────────────────────
NUM_WORDS = {
    "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9, "열": 10,
    "열한": 11, "열두": 12, "스무": 20, "이십": 20, "삼십": 30, "사십": 40, "오십": 50,
}
_NUM = r"(\d+|열한|열두|다섯|여섯|일곱|여덟|아홉|스무|이십|삼십|사십|오십|한|두|세|네|열)"


def _num(text: str) -> int:
    return int(text) if text.isdigit() else NUM_WORDS[text]


def _clean(text: str) -> str:
    text = re.sub(r"\s+", " ", text.strip())
    return re.sub(r"(에|쯤|정각|경)(?=\s|$)", "", text).strip()


def _relative(text: str) -> timedelta | None:
    """'30분 뒤', '1시간 반 후', '두 시간 있다가', '3일 뒤' → 시간 간격."""
    if not re.search(r"(뒤|(?<!오)후|있다가|이따가?|지나서)", text):   # '오후'의 '후'는 제외
        return None
    total = timedelta()
    found = False
    for value, unit in re.findall(_NUM + r"\s*(일|시간|분|초)", text):
        n = _num(value)
        total += {"일": timedelta(days=n), "시간": timedelta(hours=n),
                  "분": timedelta(minutes=n), "초": timedelta(seconds=n)}[unit]
        found = True
    if re.search(r"시간\s*반", text):
        total += timedelta(minutes=30)
    elif re.search(r"(^|\s)반\s*시간", text):
        total += timedelta(minutes=30)
        found = True
    return total if found else None


def _clock(text: str) -> tuple[int, int, str | None] | None:
    """'오후 3시 30분', '아침 7시', '15:30', '9시 반' → (시, 분, 오전/오후 힌트)."""
    m = re.search(r"(\d{1,2}):(\d{2})", text)
    if m:
        return int(m.group(1)), int(m.group(2)), "24h"
    m = re.search(_NUM + r"\s*시(?!간)\s*(?:(\d{1,2})\s*분|(반))?", text)
    if not m:
        if "정오" in text:
            return 12, 0, "24h"
        if "자정" in text:
            return 0, 0, "24h"
        return None
    hour = _num(m.group(1))
    minute = int(m.group(2)) if m.group(2) else (30 if m.group(3) else 0)
    meridiem = None
    if re.search(r"(오후|저녁|밤|낮)", text):
        meridiem = "pm"
    elif re.search(r"(오전|아침|새벽)", text):
        meridiem = "am"
    return hour, minute, meridiem


def _to_24h(hour: int, meridiem: str | None) -> int:
    if meridiem == "pm" and hour < 12:
        return hour + 12
    if meridiem == "am" and hour == 12:
        return 0
    return hour


def _day(text: str, today: date) -> date | None:
    """'오늘', '내일', '모레', '12월 25일', '12/25', '다음 주 월요일', '금요일' → 날짜."""
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", text)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    for word, days in (("글피", 3), ("모레", 2), ("내일", 1), ("오늘", 0)):
        if word in text:
            return today + timedelta(days=days)
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", text) or re.search(r"(?<![\d:])(\d{1,2})/(\d{1,2})(?![\d:])", text)
    if m:
        d = date(today.year, int(m.group(1)), int(m.group(2)))
        return d if d >= today else date(today.year + 1, d.month, d.day)
    m = re.search(r"([월화수목금토일])요일", text)
    if m and "매주" not in text and "요일마다" not in text:     # '매주 월요일'은 반복 쪽에서 처리
        target = WEEKDAYS.index(m.group(1))
        if "다음 주" in text or "다음주" in text:
            ahead = 7 - today.weekday() + target      # 다음 주(월요일 시작)의 그 요일
        else:
            ahead = (target - today.weekday()) % 7    # 이번 주 그 요일 (오늘이면 오늘)
        return today + timedelta(days=ahead)
    return None


def _repeat(text: str) -> str | None:
    if "평일" in text:
        return "weekdays"
    if "매주" in text or re.search(r"[월화수목금토일]요일마다", text):
        return "weekly"
    if "매일" in text or "날마다" in text or "아침마다" in text or "저녁마다" in text:
        return "daily"
    return None


def parse_when(text: str, now: datetime, repeat: str | None = None) -> tuple[datetime, str | None]:
    """주인이 한 말을 다음에 울릴 시각과 반복 방식으로 바꾼다. 알아듣지 못하면 ValueError."""
    raw = text
    text = _clean(text)
    if not text:
        raise ValueError("언제 알려 드릴지 알려 주세요.")
    repeat = repeat or _repeat(text)
    if repeat and repeat not in REPEATS:
        raise ValueError(f"반복은 {', '.join(REPEATS)} 중 하나예요.")

    # 1) 'YYYY-MM-DD HH:MM' 같은 정확한 시각
    m = re.fullmatch(r"(\d{4}-\d{1,2}-\d{1,2})[ T](\d{1,2}):(\d{2})(?::\d{2})?", text)
    if m:
        y, mo, d = (int(x) for x in m.group(1).split("-"))
        due = datetime(y, mo, d, int(m.group(2)), int(m.group(3)))
        return _check(due, now, raw), repeat

    # 2) '30분 뒤' 같은 상대 시간 (반복 없음)
    delta = _relative(text)
    if delta is not None:
        if repeat:
            raise ValueError("'~뒤'와 반복은 같이 쓸 수 없어요. '매일 9시'처럼 시각으로 말해 주세요.")
        return _check((now + delta).replace(microsecond=0), now, raw), None

    # 3) '내일 오후 3시', '매일 9시', '금요일 10시'
    clock = _clock(text)
    day = _day(text, now.date())
    if clock is None:
        if day is not None:
            raise ValueError(f"'{raw}'의 몇 시에 알려 드릴까요? (예: '{raw} 오전 9시')")
        raise ValueError(f"'{raw}'을(를) 시간으로 알아듣지 못했어요. "
                         "'30분 뒤', '내일 오후 3시', '매일 9시', '2026-12-25 10:00'처럼 말해 주세요.")
    hour, minute, meridiem = clock
    if not (0 <= hour <= 24 and 0 <= minute < 60) or (meridiem == "24h" and hour > 23):
        raise ValueError(f"'{raw}'의 시각이 올바르지 않아요.")

    if meridiem is None and 1 <= hour <= 12:
        # 오전·오후를 말하지 않았을 때
        if repeat is None and (day is None or day == now.date()):
            # 한 번짜리 + 오늘: 오전/오후 중 지금부터 가장 가까운 시각 ('3시'를 오후 2시에 말하면 오후 3시)
            candidates = []
            for h in (_to_24h(hour, "am"), _to_24h(hour, "pm")):
                due = datetime.combine(now.date(), time(h, minute))
                if day is None and due <= now:
                    due += timedelta(days=1)
                if due > now:
                    candidates.append(due)
            if candidates:
                return _check(min(candidates), now, raw), None
        # 그 밖에는 보통의 생활 시간으로: 1~6시는 오후, 7~11시는 오전, 12시는 낮 12시
        meridiem = "pm" if 1 <= hour <= 6 or hour == 12 else "am"
    hour = 0 if hour == 24 else _to_24h(hour, None if meridiem == "24h" else meridiem)
    at = time(hour, minute)

    if day is not None:
        due = datetime.combine(day, at)
        if repeat == "weekdays":
            due = _advance(due - timedelta(days=1), "weekdays") if due.weekday() >= 5 else due
        return _check(due, now, raw), repeat
    if repeat == "weekly":
        m = re.search(r"([월화수목금토일])요일", text)
        target = WEEKDAYS.index(m.group(1)) if m else now.weekday()
        due = datetime.combine(now.date() + timedelta(days=(target - now.weekday()) % 7), at)
        if due <= now:
            due += timedelta(days=7)
        return _check(due, now, raw), repeat
    return _check(_next_time(now, at, repeat), now, raw), repeat


def _next_time(now: datetime, at: time, repeat: str | None) -> datetime:
    """오늘 그 시각이 지났으면 다음 날 (평일 반복이면 다음 평일)."""
    due = datetime.combine(now.date(), at)
    if due <= now:
        due += timedelta(days=1)
    while repeat == "weekdays" and due.weekday() >= 5:
        due += timedelta(days=1)
    return due


def _check(due: datetime, now: datetime, raw: str) -> datetime:
    if due <= now:
        raise ValueError(f"'{raw}'은(는) 이미 지난 시각이에요 ({format_time(due, now)}).")
    if due - now > MAX_AHEAD:
        raise ValueError("1년보다 먼 일정은 아직 등록할 수 없어요.")
    return due


def _advance(due: datetime, repeat: str) -> datetime:
    if repeat == "daily":
        return due + timedelta(days=1)
    if repeat == "weekly":
        return due + timedelta(days=7)
    nxt = due + timedelta(days=1)            # weekdays
    while nxt.weekday() >= 5:
        nxt += timedelta(days=1)
    return nxt


def format_time(t: datetime, now: datetime) -> str:
    """'오늘 오후 3:00', '내일 오전 9:00', '12월 5일(금) 오후 2:30'."""
    ampm = "오전" if t.hour < 12 else "오후"
    h = t.hour % 12 or 12
    clock = f"{ampm} {h}:{t.minute:02d}"
    days = (t.date() - now.date()).days
    if days == 0:
        return f"오늘 {clock}"
    if days == 1:
        return f"내일 {clock}"
    if days == 2:
        return f"모레 {clock}"
    if days == -1:
        return f"어제 {clock}"
    year = f"{t.year}년 " if t.year != now.year else ""
    return f"{year}{t.month}월 {t.day}일({WEEKDAYS[t.weekday()]}) {clock}"


def describe(r: Reminder, now: datetime) -> str:
    rep = f", {REPEATS[r.repeat]} 반복" if r.repeat else ""
    return f"[{r.id}] {format_time(r.due_at, now)} — {r.message}{rep}"


def alarm_text(d: DueReminder, now: datetime) -> str:
    """울릴 때 방부가 하는 말 (미리 정해 둔 글이라 API 비용 없음)."""
    if d.late:
        return f"늦었지만 알려 드려요! {format_time(d.scheduled, now)}에 '{d.reminder.message}' 알림이 있었어요."
    return f"알려 드릴 시간이에요! {d.reminder.message}"


# ── 저장소 ────────────────────────────────────────────────
class ReminderStore:
    def __init__(self, path: str | Path = "data/reminders.json"):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.items: list[Reminder] = self._load()

    def add(self, message: str, when: str, now: datetime | None = None, repeat: str | None = None) -> Reminder:
        now = now or datetime.now()
        message = (message or "").strip()
        if not message:
            raise ValueError("무엇을 알려 드릴지 알려 주세요.")
        due, rep = parse_when(when, now, repeat)
        with self.lock:
            if len(self.items) >= MAX_REMINDERS:
                raise ValueError(f"알림은 {MAX_REMINDERS}개까지 등록할 수 있어요. 안 쓰는 알림을 지워 주세요.")
            r = Reminder(id=self._new_id(), message=message[:200], due=due.isoformat(timespec="seconds"),
                         repeat=rep, created=now.isoformat(timespec="seconds"))
            self.items.append(r)
            self._save()
            return r

    def list(self) -> list[Reminder]:
        with self.lock:
            return sorted(self.items, key=lambda r: r.due_at)

    def cancel(self, rid: str) -> Reminder | None:
        with self.lock:
            for r in self.items:
                if r.id == rid.strip().strip("[]"):
                    self.items.remove(r)
                    self._save()
                    return r
        return None

    def next_due(self) -> datetime | None:
        with self.lock:
            return min((r.due_at for r in self.items), default=None)

    def pop_due(self, now: datetime | None = None) -> list[DueReminder]:
        """울릴 때가 된 알림을 꺼낸다. 한 번짜리는 지우고, 반복은 지금 이후의 다음 시각으로 넘긴다."""
        now = now or datetime.now()
        out: list[DueReminder] = []
        with self.lock:
            for r in sorted(self.items, key=lambda r: r.due_at):
                scheduled = r.due_at
                if scheduled > now:
                    continue
                out.append(DueReminder(r, scheduled, late=now - scheduled > LATE_GRACE))
                if r.repeat:
                    nxt = scheduled
                    while nxt <= now:                 # 꺼져 있던 동안 여러 번 지났어도 한 번만 알림
                        nxt = _advance(nxt, r.repeat)
                    r.due = nxt.isoformat(timespec="seconds")
                else:
                    self.items.remove(r)
            if out:
                self._save()
        return out

    # 내부
    def _new_id(self) -> str:
        used = {r.id for r in self.items}
        n = 1
        while f"r{n}" in used:
            n += 1
        return f"r{n}"

    def _load(self) -> list[Reminder]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            items = [Reminder(**{k: d.get(k) for k in ("id", "message", "due", "repeat", "created")})
                     for d in data.get("reminders", [])]
            for r in items:
                r.due_at                                   # 시각 형식 확인
                if r.repeat not in (None, *REPEATS):
                    r.repeat = None
            return items
        except (ValueError, TypeError, AttributeError):   # 깨졌거나 UTF-8이 아닌 파일
            broken = self.path.with_suffix(".broken.json")
            try:
                self.path.replace(broken)                  # 지우지 않고 옆에 남겨 둠
            except OSError:
                pass
            return []

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"reminders": [asdict(r) for r in self.items]}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)                             # 쓰다가 꺼져도 파일이 깨지지 않게


# ── 도구 ──────────────────────────────────────────────────
def make_reminder_tools(store: ReminderStore, now=datetime.now) -> list[Tool]:
    def set_reminder(args: dict) -> str:
        try:
            r = store.add(str(args.get("message", "")), str(args.get("when", "")), now(), args.get("repeat") or None)
        except ValueError as e:
            raise ToolError(str(e)) from e
        return f"알림을 등록했어요: {describe(r, now())}"

    def list_reminders(args: dict) -> str:
        items = store.list()
        if not items:
            return "등록된 알림이 없어요."
        t = now()
        return "등록된 알림:\n" + "\n".join(describe(r, t) for r in items)

    def cancel_reminder(args: dict) -> str:
        r = store.cancel(str(args.get("id", "")))
        if r is None:
            raise ToolError("그런 알림이 없어요. list_reminders로 번호를 먼저 확인하세요.")
        return f"알림을 지웠어요: {describe(r, now())}"

    return [
        Tool(
            name="set_reminder",
            description=("정해진 시각에 주인에게 알림을 울린다. 주인이 '~뒤에/~시에 알려줘', '깨워줘', "
                         "'매일 ~시에 말해줘'처럼 분명하게 부탁했을 때만 쓴다. 시각은 직접 계산하지 말고 "
                         "주인이 한 말을 when에 그대로 넣는다. 결과로 받은 정확한 시각을 주인에게 확인해 준다."),
            input_schema={
                "type": "object",
                "properties": {
                    "message": {"type": "string", "description": "알려 줄 내용 (예: '물 마시기', '회의')"},
                    "when": {"type": "string", "description": "주인이 말한 시간 표현 그대로. 예: '30분 뒤', "
                             "'내일 오후 3시', '매일 9시', '평일 8시 반', '금요일 10시', '2026-12-25 10:00'"},
                    "repeat": {"type": "string", "enum": list(REPEATS),
                               "description": "반복 (when에 '매일' 등이 있으면 생략 가능)"},
                },
                "required": ["message", "when"],
            },
            func=set_reminder,
        ),
        Tool(
            name="list_reminders",
            description="등록된 알림(일정) 목록을 본다. 번호([r1] 등)와 시각이 나온다.",
            input_schema={"type": "object", "properties": {}},
            func=list_reminders,
        ),
        Tool(
            name="cancel_reminder",
            description="등록된 알림을 지운다. 주인이 취소해 달라고 했을 때만 쓴다. 번호를 모르면 먼저 list_reminders를 쓴다.",
            input_schema={
                "type": "object",
                "properties": {"id": {"type": "string", "description": "알림 번호 (예: r1)"}},
                "required": ["id"],
            },
            func=cancel_reminder,
        ),
    ]
