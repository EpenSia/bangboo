"""감정에 따라 달라지는 '먼저 말 걸기' 트리거들.

모두 미리 정해 둔 문장 중에서 상태(기분·에너지·만난 간격·시간대)에 맞는 것을 고른다 → API 크레딧을 쓰지 않음.
- 인사: 프로그램을 켰을 때, 그리고 하루 첫 브리핑(인사 + 오늘 날씨)
- 서운함: 켜 둔 채로 오래 말을 안 걸면 삐져서 먼저 한마디
- 에너지 부족: 배터리가 바닥나면 충전해 달라고
- 쉬는 시간: 오래 쉬지 않고 PC를 쓰면 기지개 켜자고
"""

from __future__ import annotations

import threading
from datetime import date, datetime, timedelta
from typing import Callable

from logic_core.state import LONELY_AFTER_HOURS, BangbooState
from logic_core.triggers import Notice

StateGetter = Callable[[], BangbooState]

SULKY_MOOD = -20         # 이하면 삐진 상태 (state.emotion()의 sad 기준과 같음)
LOW_ENERGY = 15
BREAK_AFTER_MIN = 120    # 이만큼 쉬지 않고 쓰면 쉬자고
IDLE_RESET_MIN = 5       # 이만큼 손을 떼면 '쉰 것'으로 봄
WEATHER_WAIT = timedelta(minutes=2)   # 날씨를 이만큼 기다렸다가 없으면 날씨 없이 브리핑


def time_greeting(hour: int) -> str:
    if 5 <= hour < 11:
        return "좋은 아침이에요!"
    if 11 <= hour < 17:
        return "좋은 오후예요!"
    if 17 <= hour < 22:
        return "좋은 저녁이에요!"
    return "늦은 시간이네요."


def greeting_text(state: BangbooState, now: datetime) -> tuple[str, str]:
    """프로그램을 켰을 때의 인사 (문장, 감정). 오랜만인지, 삐졌는지, 지쳤는지에 따라 달라짐."""
    gap = now - state.last_interaction
    days = gap.days
    sulky = state.mood <= SULKY_MOOD
    low = state.energy < LOW_ENERGY

    if days >= 2:
        if sulky:
            text, emotion = f"…{days}일 동안 어디 갔었어요? 흥. …그래도 와 줘서 다행이에요.", "sad"
        else:
            text, emotion = f"보고 싶었어요! {days}일 만이에요!", "excited"
    elif sulky:
        text, emotion = "…왔어요? 저 좀 서운했던 거 알아요?", "sad"
    else:
        text, emotion = f"{time_greeting(now.hour)} 오늘도 같이 힘내요!", "happy"

    if low:
        text += " 그런데 배터리가 거의 없어요… 충전해 줄래요?"
        emotion = "sleepy" if not sulky else emotion
    return text, emotion


def _when(t: datetime, now: datetime) -> str:
    """'오늘 09:10' / '어제 23:40' / '12월 3일 18:00'처럼 사람이 읽기 쉬운 시각."""
    if t.date() == now.date():
        return f"오늘 {t:%H:%M}"
    if t.date() == now.date() - timedelta(days=1):
        return f"어제 {t:%H:%M}"
    return f"{t.month}월 {t.day}일 {t:%H:%M}"


def greeting_reason(state: BangbooState, now: datetime) -> str:
    """greeting_text가 그 인사를 고른 이유. 나중에 '왜 서운했어?'라고 물으면 Claude가 이걸 보고 답한다."""
    gap = now - state.last_interaction
    hours = int(gap.total_seconds() // 3600)
    sulky = state.mood <= SULKY_MOOD
    parts = []
    if gap.days >= 2:
        parts.append(f"마지막으로 이야기한 {_when(state.last_interaction, now)} 이후 {gap.days}일 만에 다시 만남")
        if sulky:
            parts.append("그동안 못 봐서 서운해진 상태였음")
    elif sulky:
        if hours >= 1:
            parts.append(f"마지막으로 이야기한 {_when(state.last_interaction, now)} 이후 {hours}시간 넘게 "
                         "말을 못 해서 서운해진 상태였음")
        else:
            parts.append("기분이 가라앉아 서운해진 상태였음")
    if state.energy < LOW_ENERGY:
        parts.append("에너지(배터리)가 거의 바닥이라 충전을 부탁함")
    return ", ".join(parts)


def farewell_text(state: BangbooState, now: datetime) -> tuple[str, str]:
    """종료할 때 인사 (문장, 감정). 시간대·기분·에너지에 따라 달라짐."""
    sulky = state.mood <= SULKY_MOOD
    if sulky:
        return "…벌써 가요? 다음엔 조금 더 같이 있어 줘요. 잘 가요.", "sad"
    if state.energy < LOW_ENERGY:
        return "마침 배터리도 바닥이었어요. 충전하면서 푹 쉬고 있을게요. 또 불러 주세요!", "sleepy"
    if now.hour >= 22 or now.hour < 5:
        return "오늘도 정말 수고 많았어요. 좋은 꿈 꾸세요! 저도 이만 잠들게요.", "sleepy"
    if now.hour < 11:
        return "벌써 가요? 오늘 하루도 힘내요! 저는 이만 잠깐 잠들게요.", "happy"
    if now.hour >= 17:
        return "오늘도 고생 많았어요! 저녁 맛있게 먹고 푹 쉬어요. 저는 이만 잠들게요.", "happy"
    return "수고했어요! 필요하면 언제든 다시 불러 주세요. 이만 잠들게요.", "happy"


# ── 하루 첫 브리핑 (인사 + 오늘 날씨) ─────────────────────
class DailyBriefingTrigger:
    """하루에 한 번: 오늘 아직 인사를 안 했으면 인사 + 날씨, 했으면 날씨만."""

    def __init__(self, get_state: StateGetter, get_weather_line: Callable[[], str | None],
                 started_at: datetime | None = None):
        self.get_state = get_state
        self.get_weather_line = get_weather_line
        self.started_at = started_at or datetime.now()
        self.greeted_on: date | None = None   # 화면이 시작 인사를 하면 오늘 날짜를 넣어 줌

    def check(self, now: datetime) -> list[Notice]:
        weather = self.get_weather_line()
        if weather is None and now - self.started_at < WEATHER_WAIT:
            return []   # 날씨를 가져오는 중일 수 있으니 조금 기다림
        greeted = self.greeted_on == now.date()
        if greeted and not weather:
            return []   # 인사도 했고 날씨도 없으면 할 말이 없음
        reason = "하루 첫 브리핑으로 오늘 날씨를 알려 줌"
        if greeted:
            text, emotion = f"오늘 날씨 알려 드릴게요. {weather}", "neutral"
        else:
            state = self.get_state()
            text, emotion = greeting_text(state, now)
            reason = greeting_reason(state, now) or "오늘 처음 만나서 인사함"
            if weather:
                text = f"{text} {weather}"
        return [Notice(id=f"daily-briefing:{now.date().isoformat()}", text=text, emotion=emotion, reason=reason)]


# ── 서운함 ────────────────────────────────────────────────
class LonelyTrigger:
    """켜 둔 채로 오래 말을 안 걸면 한 번 먼저 말을 건다. 기분에 따라 말투가 다름."""

    def __init__(self, get_state: StateGetter):
        self.get_state = get_state

    def check(self, now: datetime) -> list[Notice]:
        state = self.get_state()
        if now - state.last_interaction < timedelta(hours=LONELY_AFTER_HOURS):
            return []
        if state.mood <= -50:
            text, emotion = "…계속 저 모른 척할 거예요? 흥!", "angry"
        elif state.mood <= SULKY_MOOD:
            text, emotion = "…저 여기 있어요. 심심해요.", "sad"
        else:
            text, emotion = "주인님, 바빠요? 저 여기서 기다리고 있어요~", "neutral"
        hours = int((now - state.last_interaction).total_seconds() // 3600)
        reason = f"켜 둔 채로 {hours}시간 넘게 주인이 말을 걸지 않아서 먼저 말을 걺"
        # 마지막으로 이야기한 시각이 같으면 같은 알림 → 말을 걸기 전까지 한 번만
        return [Notice(id=f"lonely:{state.last_interaction.isoformat()}", text=text, emotion=emotion, reason=reason)]


# ── 에너지 부족 ───────────────────────────────────────────
class LowEnergyTrigger:
    def __init__(self, get_state: StateGetter):
        self.get_state = get_state

    def check(self, now: datetime) -> list[Notice]:
        state = self.get_state()
        if state.energy >= LOW_ENERGY:
            return []
        if state.mood <= SULKY_MOOD:
            text = "배터리가 다 돼 가요… 충전도 안 해 주고… 흑."
        else:
            text = "배터리가 거의 없어요… '충전해 줄게'라고 말해 주면 기운 날 것 같아요!"
        return [Notice(id=f"low-energy:{now.date().isoformat()}", text=text, emotion="sleepy",
                       reason="에너지(배터리)가 거의 바닥나서 충전을 부탁함")]


# ── 쉬는 시간 ─────────────────────────────────────────────
class BreakReminderTrigger:
    """키보드·마우스를 쉬지 않고 오래 쓰면 기지개를 켜자고 한다.

    idle_seconds: 마지막 입력 후 지난 초 (Windows에서만 알 수 있음, 모르면 None → 이 트리거는 쉼)"""

    def __init__(self, get_state: StateGetter, idle_seconds: Callable[[], float | None],
                 after_min: int = BREAK_AFTER_MIN, idle_reset_min: int = IDLE_RESET_MIN):
        self.get_state = get_state
        self.idle_seconds = idle_seconds
        self.after = timedelta(minutes=after_min)
        self.idle_reset = timedelta(minutes=idle_reset_min)
        self.session_start: datetime | None = None

    def check(self, now: datetime) -> list[Notice]:
        idle = self.idle_seconds()
        if idle is None:
            return []
        idle_for = timedelta(seconds=idle)
        if idle_for >= self.idle_reset:
            self.session_start = None   # 자리를 비웠으니 쉰 것으로 봄
            return []
        if self.session_start is None:
            self.session_start = now - idle_for
            return []
        worked = now - self.session_start
        if worked < self.after:
            return []
        hours = int(worked.total_seconds() // 3600)
        block = int(worked / self.after)   # 2시간마다 한 번씩
        if self.get_state().mood <= SULKY_MOOD:
            text = f"…{hours}시간째 화면만 보고 저는 안 보네요. 기지개라도 켜요."
            emotion = "sad"
        else:
            text = f"벌써 {hours}시간째 열일 중이에요! 기지개 한 번 켜고 물 한 잔 어때요?"
            emotion = "happy"
        return [Notice(id=f"break:{self.session_start.isoformat()}:{block}", text=text, emotion=emotion)]


# ── 오늘 날씨 한 줄 (배경에서 가져와 두기) ─────────────────
class WeatherLine:
    """하루 한 번 배경 스레드에서 날씨를 가져와 한 줄로 만들어 둔다. (UI가 멈추지 않게)"""

    def __init__(self, fetch_weather: Callable[[], dict]):
        self.fetch_weather = fetch_weather
        self.day: date | None = None
        self.line: str | None = None
        self._thread: threading.Thread | None = None

    def get(self, today: date | None = None) -> str | None:
        today = today or date.today()
        if self.day == today:
            return self.line
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._refresh, args=(today,), daemon=True)
            self._thread.start()
        return None

    def _refresh(self, today: date) -> None:
        try:
            self.line = format_weather_line(self.fetch_weather())
        except Exception:
            self.line = None   # 실패하면 오늘은 날씨 없이 인사
        self.day = today


def format_weather_line(w: dict) -> str:
    now, today = w["현재"], w["오늘"]
    line = f"오늘 {w['지역']}은(는) {now['날씨']}, {today['최저']}~{today['최고']}예요."
    rain = int(str(today.get("강수확률", "0")).rstrip("%") or 0)
    if rain >= 60:
        line += " 비 올 확률이 높으니 우산 챙기세요!"
    return line
