"""집중 모드 (뽀모도로): "25분 집중할게" → 집중 → 쉬는 시간 → (여러 번이면) 다시 집중 → 끝.

- 집중하는 동안은 방해 금지(먼저 말 걸지 않기). 쉬는 시간에는 풀어 준다. (app이 처리)
- 주인이 부탁한 알림이라 끝나는 순간은 조용한 시간·방해 금지와 상관없이 알린다.
- 방부를 껐다 켜도 이어지게 data/focus.json에 저장. 하루 집중한 시간도 남긴다 (30일치).
- 도구는 대화 스레드, 타이머 확인은 화면 스레드에서 부르므로 잠금을 건다.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from logic_core.tools import Tool, ToolError

DEFAULT_FOCUS_MIN = 25
DEFAULT_BREAK_MIN = 5
FOCUS_RANGE = (1, 180)
BREAK_RANGE = (0, 60)
ROUNDS_RANGE = (1, 8)
HISTORY_DAYS = 30


@dataclass
class FocusSession:
    phase: str                    # "focus" | "break"
    task: str
    focus_min: int
    break_min: int
    rounds: int
    round: int                    # 지금 몇 번째 (1부터)
    ends: str                     # 이번 단계가 끝나는 시각 (ISO)
    phase_started: str
    paused_left: float | None = None    # 멈췄으면 남은 초
    dnd_before: bool | None = None      # 집중 모드가 켜기 전 방해 금지 상태 (끝나면 되돌림)

    def ends_at(self) -> datetime:
        return datetime.fromisoformat(self.ends)

    def started_at(self) -> datetime:
        return datetime.fromisoformat(self.phase_started)

    def left(self, now: datetime) -> float:
        if self.paused_left is not None:
            return self.paused_left
        return max(0.0, (self.ends_at() - now).total_seconds())


@dataclass
class FocusEvent:
    kind: str        # "break" (집중 끝 → 쉬기), "focus" (쉬기 끝 → 다음 집중), "done"
    text: str
    focus_minutes: int = 0   # 이번에 끝낸 집중 시간 (간식 포인트 보상용, 쉬는 시간만 끝났으면 0)


def clamp(value, lo: int, hi: int, default: int) -> int:
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def mmss(seconds: float) -> str:
    s = int(seconds + 0.999)       # 남은 시간은 올림 (0:00이 되기 전에 끝나 보이지 않게)
    return f"{s // 60}:{s % 60:02d}"


def minutes_text(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes}분"
    h, m = divmod(minutes, 60)
    return f"{h}시간 {m}분" if m else f"{h}시간"


class FocusTimer:
    def __init__(self, path: str | Path = "data/focus.json", now: Callable[[], datetime] = datetime.now):
        self.path = Path(path)
        self.now = now
        self._lock = threading.RLock()
        self.session: FocusSession | None = None
        self.history: dict[str, dict] = {}
        self.dnd_restore: bool | None = None   # 끝난(끝낸) 세션이 켜기 전 방해 금지 상태 (app이 가져가서 되돌림)
        self._load()

    # ── 상태 ──────────────────────────────────────────────
    @property
    def active(self) -> bool:
        return self.session is not None

    @property
    def focusing(self) -> bool:
        """지금 '집중' 단계인가 (멈춘 상태도 포함). 방해 금지는 이때만."""
        with self._lock:
            return self.session is not None and self.session.phase == "focus"

    def badge(self) -> str:
        """캐릭터 옆 작은 표시: '🍅 24:59', '☕ 4:59', '⏸ 12:00'. 꺼져 있으면 ''."""
        with self._lock:
            s = self.session
            if s is None:
                return ""
            icon = "⏸" if s.paused_left is not None else ("🍅" if s.phase == "focus" else "☕")
            rounds = f" {s.round}/{s.rounds}" if s.rounds > 1 else ""
            return f"{icon} {mmss(s.left(self.now()))}{rounds}"

    def today_minutes(self) -> int:
        with self._lock:
            return int(self.history.get(self.now().date().isoformat(), {}).get("minutes", 0))

    def status_text(self) -> str:
        with self._lock:
            today = self.today_minutes()
            total = f"오늘 집중한 시간: {minutes_text(today)}" if today else "오늘은 아직 끝낸 집중이 없어요."
            s = self.session
            if s is None:
                return f"집중 모드가 꺼져 있어요. {total}"
            what = f"'{s.task}' " if s.task else ""
            phase = "집중" if s.phase == "focus" else "쉬는 시간"
            paused = " (멈춤)" if s.paused_left is not None else ""
            rounds = f", {s.round}/{s.rounds}번째" if s.rounds > 1 else ""
            return f"{what}{phase} 중{paused}{rounds}: {mmss(s.left(self.now()))} 남았어요. {total}"

    # ── 조작 ──────────────────────────────────────────────
    def start(self, minutes=DEFAULT_FOCUS_MIN, break_minutes=DEFAULT_BREAK_MIN, rounds=1, task: str = "",
              dnd_before: bool | None = None) -> FocusSession:
        with self._lock:
            if self.session is not None:
                raise ToolError(f"이미 집중 모드예요. {self.status_text()} 새로 하려면 먼저 끝내 주세요.")
            focus = clamp(minutes, *FOCUS_RANGE, DEFAULT_FOCUS_MIN)
            rest = clamp(break_minutes, *BREAK_RANGE, DEFAULT_BREAK_MIN)
            count = clamp(rounds, *ROUNDS_RANGE, 1)
            now = self.now()
            self.session = FocusSession(
                phase="focus", task=str(task or "").strip()[:40], focus_min=focus, break_min=rest, rounds=count,
                round=1, ends=(now + timedelta(minutes=focus)).isoformat(), phase_started=now.isoformat(),
                dnd_before=dnd_before)
            self._save()
            return self.session

    def stop(self) -> tuple[int, bool | None]:
        """끝내기 → (이번 집중에서 채운 분, 켜기 전 방해 금지 상태)."""
        with self._lock:
            s = self.session
            if s is None:
                raise ToolError("지금은 집중 모드가 아니에요.")
            done = 0
            if s.phase == "focus":
                spent = s.focus_min * 60 - s.left(self.now())
                done = int(spent // 60)
                self._record(done, finished=False)
            self.dnd_restore = s.dnd_before
            self.session = None
            self._save()
            return done, s.dnd_before

    def pause(self) -> None:
        with self._lock:
            s = self._need()
            if s.paused_left is not None:
                raise ToolError("이미 멈춰 있어요.")
            s.paused_left = s.left(self.now())
            self._save()

    def resume(self) -> None:
        with self._lock:
            s = self._need()
            if s.paused_left is None:
                raise ToolError("멈춰 있지 않아요.")
            now = self.now()
            s.ends = (now + timedelta(seconds=s.paused_left)).isoformat()
            s.paused_left = None
            self._save()

    def extend(self, minutes) -> None:
        with self._lock:
            s = self._need()
            add = clamp(minutes, 1, 60, 5)
            if s.paused_left is not None:
                s.paused_left += add * 60
            else:
                s.ends = (s.ends_at() + timedelta(minutes=add)).isoformat()
            if s.phase == "focus":
                s.focus_min += add
            else:
                s.break_min += add
            self._save()

    def _need(self) -> FocusSession:
        if self.session is None:
            raise ToolError("지금은 집중 모드가 아니에요.")
        return self.session

    # ── 시간 흐름 ─────────────────────────────────────────
    def poll(self) -> list[FocusEvent]:
        """끝난 단계를 넘기고 알릴 일을 돌려준다. 방부가 꺼져 있던 사이 여러 단계가 지났으면 마지막 것만."""
        with self._lock:
            events: list[FocusEvent] = []
            now = self.now()
            finished = 0
            while self.session is not None and self.session.paused_left is None and now >= self.session.ends_at():
                if self.session.phase == "focus":
                    finished += self.session.focus_min
                events.append(self._advance())
            if events:
                self._save()
                events[-1].focus_minutes = finished
            return events[-1:]

    def _advance(self) -> FocusEvent:
        s = self.session
        assert s is not None
        end = s.ends_at()
        what = f"'{s.task}' " if s.task else ""
        if s.phase == "focus":
            self._record(s.focus_min, finished=True, when=end)
            if s.break_min > 0:
                s.phase, s.phase_started = "break", end.isoformat()
                s.ends = (end + timedelta(minutes=s.break_min)).isoformat()
                last = s.round >= s.rounds
                tail = " 쉬고 나면 끝이에요." if last else f" 쉬고 나서 {s.round + 1}번째 집중을 시작할게요."
                return FocusEvent("break", f"{what}{s.focus_min}분 집중 끝! 수고했어요. {s.break_min}분 쉬어요.{tail}")
            if s.round < s.rounds:
                return self._next_round(end, f"{what}{s.focus_min}분 집중 끝! ")
            return self._finish(f"{what}{s.focus_min}분 집중 끝! 수고했어요.")
        if s.round < s.rounds:
            return self._next_round(end, "쉬는 시간 끝! ")
        return self._finish("쉬는 시간도 끝났어요. 집중 모드를 마칠게요.")

    def _next_round(self, end: datetime, head: str) -> FocusEvent:
        s = self.session
        s.round += 1
        s.phase, s.phase_started = "focus", end.isoformat()
        s.ends = (end + timedelta(minutes=s.focus_min)).isoformat()
        return FocusEvent("focus", f"{head}{s.round}번째 집중 {s.focus_min}분 시작해요. 힘내요!")

    def _finish(self, text: str) -> FocusEvent:
        self.dnd_restore = self.session.dnd_before
        self.session = None
        today = self.today_minutes()
        return FocusEvent("done", f"{text} 오늘 모두 {minutes_text(today)} 집중했어요.")

    def phase_key(self) -> tuple | None:
        """단계가 바뀌었는지 알아보는 열쇠 (방해 금지는 단계가 바뀔 때만 맞춤 → 주인이 중간에 바꾼 건 존중)."""
        with self._lock:
            s = self.session
            return None if s is None else (s.phase, s.round, s.phase_started)

    def take_dnd_restore(self) -> bool | None:
        with self._lock:
            value, self.dnd_restore = self.dnd_restore, None
            return value

    # ── 기록·저장 ─────────────────────────────────────────
    def _record(self, minutes: int, finished: bool, when: datetime | None = None) -> None:
        if minutes <= 0:
            return
        day = (when or self.now()).date().isoformat()
        entry = self.history.setdefault(day, {"minutes": 0, "sessions": 0})
        entry["minutes"] = int(entry.get("minutes", 0)) + minutes
        if finished:
            entry["sessions"] = int(entry.get("sessions", 0)) + 1
        cutoff = (self.now().date() - timedelta(days=HISTORY_DAYS)).isoformat()
        self.history = {d: v for d, v in self.history.items() if d >= cutoff}

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        hist = data.get("history")
        if isinstance(hist, dict):
            self.history = {str(k): v for k, v in hist.items() if isinstance(v, dict)}
        sess = data.get("session")
        if isinstance(sess, dict):
            try:
                s = FocusSession(**{k: sess[k] for k in FocusSession.__dataclass_fields__ if k in sess})
                s.ends_at(), s.started_at()
                if s.phase in ("focus", "break"):
                    self.session = s
            except (TypeError, ValueError):
                self.session = None

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = {"session": asdict(self.session) if self.session else None, "history": self.history}
            self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass                       # 저장 실패해도 타이머는 계속


# ── '/focus' 명령 ─────────────────────────────────────────
FOCUS_USAGE = ("사용법: /focus 25 (25분 집중, 5분 휴식)  /focus 50 10 (50분 집중, 10분 휴식)  /focus 25 5 4 (4번 반복)\n"
               "        /focus stop  /focus pause  /focus resume  /focus (지금 상태)")


@dataclass
class FocusCommand:
    action: str                    # start / stop / pause / resume / status
    minutes: int = DEFAULT_FOCUS_MIN
    break_minutes: int = DEFAULT_BREAK_MIN
    rounds: int = 1


_ACTION_WORDS = {
    "stop": "stop", "end": "stop", "끝": "stop", "그만": "stop", "off": "stop",
    "pause": "pause", "멈춤": "pause", "resume": "resume", "계속": "resume", "status": "status",
}


def parse_focus_command(text: str) -> FocusCommand:
    parts = text.strip().split()
    if not parts or parts[0].lower() not in ("/focus", "/집중"):
        raise ValueError(FOCUS_USAGE)
    args = parts[1:]
    if not args:
        return FocusCommand("status")
    word = args[0].lower()
    if word in _ACTION_WORDS and len(args) == 1:
        return FocusCommand(_ACTION_WORDS[word])
    if word in ("start", "시작"):
        args = args[1:]
    nums = []
    for a in args:
        m = re.fullmatch(r"(\d+)(?:분|m|min)?", a.lower())
        if not m:
            raise ValueError(FOCUS_USAGE)
        nums.append(int(m.group(1)))
    if len(nums) > 3:
        raise ValueError(FOCUS_USAGE)
    focus = nums[0] if nums else DEFAULT_FOCUS_MIN
    rest = nums[1] if len(nums) > 1 else DEFAULT_BREAK_MIN
    rounds = nums[2] if len(nums) > 2 else 1
    if not FOCUS_RANGE[0] <= focus <= FOCUS_RANGE[1]:
        raise ValueError(f"집중 시간은 {FOCUS_RANGE[0]}~{FOCUS_RANGE[1]}분으로 정해 주세요.")
    if not BREAK_RANGE[0] <= rest <= BREAK_RANGE[1]:
        raise ValueError(f"쉬는 시간은 {BREAK_RANGE[0]}~{BREAK_RANGE[1]}분으로 정해 주세요.")
    if not ROUNDS_RANGE[0] <= rounds <= ROUNDS_RANGE[1]:
        raise ValueError(f"반복은 {ROUNDS_RANGE[0]}~{ROUNDS_RANGE[1]}번으로 정해 주세요.")
    return FocusCommand("start", focus, rest, rounds)


def start_text(s: FocusSession) -> str:
    what = f"'{s.task}' " if s.task else ""
    rest = f", 끝나면 {s.break_min}분 쉬어요" if s.break_min else ""
    rounds = f" ({s.rounds}번 반복)" if s.rounds > 1 else ""
    return f"{what}{s.focus_min}분 집중 시작!{rounds}{rest}. 그동안은 먼저 말 걸지 않을게요."


# ── 도구 ──────────────────────────────────────────────────
def make_focus_tool(
    timer: FocusTimer,
    on_start: Callable[[], bool | None] = lambda: None,
    on_change: Callable[[], None] = lambda: None,
) -> Tool:
    """on_start: 시작 직전에 불러서 지금 방해 금지 상태를 받음 (끝날 때 되돌리려고).
    on_change: 상태가 바뀐 뒤 (화면 표시·방해 금지 맞추기). 대화 스레드에서 불리므로 app이 신호로 넘긴다."""
    def run(args: dict) -> str:
        action = args.get("action") or "status"
        if action == "start":
            s = timer.start(args.get("minutes", DEFAULT_FOCUS_MIN), args.get("break_minutes", DEFAULT_BREAK_MIN),
                            args.get("rounds", 1), args.get("task", ""), dnd_before=on_start())
            on_change()
            return start_text(s)
        if action == "stop":
            done, _ = timer.stop()
            on_change()
            return (f"집중 모드를 끝냈어요. 이번에 {minutes_text(done)} 집중했어요. " if done else "집중 모드를 끝냈어요. ") \
                + timer.status_text().split(". ", 1)[-1]
        if action == "pause":
            timer.pause()
            on_change()
            return f"잠깐 멈췄어요. {timer.status_text()}"
        if action == "resume":
            timer.resume()
            on_change()
            return f"다시 시작했어요. {timer.status_text()}"
        if action == "extend":
            timer.extend(args.get("minutes", 5))
            on_change()
            return f"시간을 늘렸어요. {timer.status_text()}"
        return timer.status_text()

    def describe(a: dict) -> str:
        action = a.get("action") or "status"
        if action == "start":
            m = clamp(a.get("minutes", DEFAULT_FOCUS_MIN), *FOCUS_RANGE, DEFAULT_FOCUS_MIN)
            return f"{m}분 집중 모드를 시작할게요."
        return {"stop": "집중 모드를 끝낼게요.", "pause": "집중 타이머를 잠깐 멈출게요.",
                "resume": "집중 타이머를 다시 시작할게요.", "extend": "집중 시간을 늘릴게요."}.get(
            action, "")                    # 상태 보기는 알림 없이

    return Tool(
        name="focus_mode",
        description=("집중 모드(뽀모도로 타이머). '25분 집중할게', '50분 공부하고 10분 쉴래', '집중 모드 끝내줘', "
                     "'잠깐 멈춰', '5분만 더', '오늘 얼마나 집중했어?'에 쓴다. 집중하는 동안 방부는 먼저 말을 걸지 않고, "
                     "끝나면 알린다. 시간을 말하지 않으면 25분 집중 + 5분 휴식. 정해진 시각에 한 번 울리는 알림은 reminder 도구를 쓴다."),
        input_schema={
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["start", "stop", "pause", "resume", "extend", "status"]},
                "minutes": {"type": "integer", "description": "start: 집중 분 (1~180), extend: 늘릴 분"},
                "break_minutes": {"type": "integer", "description": "쉬는 분 (0~60, 0이면 쉬지 않음)"},
                "rounds": {"type": "integer", "description": "집중·휴식 반복 횟수 (1~8)"},
                "task": {"type": "string", "description": "무엇에 집중하는지 (짧게, 선택)"},
            },
            "required": ["action"],
        },
        func=run, permission="notify", describe_action=describe,
    )
