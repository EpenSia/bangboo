"""감정에 따라 달라지는 '먼저 말 걸기' 테스트."""

import time as time_module
from datetime import date, datetime, timedelta

import pytest

from logic_core.proactive import (
    BreakReminderTrigger, DailyBriefingTrigger, LonelyTrigger, LowEnergyTrigger, WeatherLine, format_weather_line,
    greeting_text, time_greeting,
)
from logic_core.state import BangbooState
from logic_core.triggers import NoticeManager

NOW = datetime(2026, 12, 1, 9, 0)
WEATHER = {"지역": "서울", "현재": {"날씨": "맑음"}, "오늘": {"최고": "8°C", "최저": "-1°C", "강수확률": "10%"}}


def state(mood=20, energy=80, last_seen=NOW):
    return BangbooState(mood=mood, energy=energy, last_update=NOW, last_interaction=last_seen)


# ── 인사 ──────────────────────────────────────────────────
@pytest.mark.parametrize("hour, word", [(7, "아침"), (14, "오후"), (19, "저녁"), (23, "늦은")])
def test_time_greeting(hour, word):
    assert word in time_greeting(hour)


def test_normal_greeting():
    text, emotion = greeting_text(state(), NOW)
    assert "좋은 아침" in text and emotion == "happy"


def test_long_absence_happy_vs_sulky():
    text, emotion = greeting_text(state(mood=10, last_seen=NOW - timedelta(days=3)), NOW)
    assert "보고 싶었어요" in text and "3일" in text and emotion == "excited"
    text, emotion = greeting_text(state(mood=-30, last_seen=NOW - timedelta(days=3)), NOW)
    assert "흥" in text and emotion == "sad"          # 삐졌으면 삐진 대로


def test_sulky_greeting_same_day():
    text, emotion = greeting_text(state(mood=-25), NOW)
    assert "서운" in text and emotion == "sad"


def test_low_energy_greeting_asks_for_charge():
    text, emotion = greeting_text(state(energy=5), NOW)
    assert "충전" in text and emotion == "sleepy"


# ── 하루 첫 브리핑 ────────────────────────────────────────
def test_briefing_greets_with_weather_once_a_day(tmp_path):
    daily = DailyBriefingTrigger(lambda: state(), lambda: "오늘 서울은(는) 맑음이에요.", started_at=NOW)
    m = NoticeManager([daily], tmp_path / "n.json")
    [n] = m.poll(NOW)
    assert "좋은 아침" in n.text and "맑음" in n.text
    assert m.poll(NOW + timedelta(hours=3)) == []
    assert len(m.poll(NOW + timedelta(days=1))) == 1      # 다음 날 또


def test_briefing_after_startup_greeting_is_weather_only():
    daily = DailyBriefingTrigger(lambda: state(), lambda: "오늘 서울은(는) 맑음이에요.", started_at=NOW)
    daily.greeted_on = NOW.date()
    [n] = daily.check(NOW)
    assert n.text.startswith("오늘 날씨 알려 드릴게요") and "좋은 아침" not in n.text


def test_briefing_waits_for_weather_then_goes_without():
    daily = DailyBriefingTrigger(lambda: state(), lambda: None, started_at=NOW)
    assert daily.check(NOW + timedelta(minutes=1)) == []           # 날씨 기다리는 중
    [n] = daily.check(NOW + timedelta(minutes=3))
    assert "좋은 아침" in n.text                                    # 날씨 없이 인사만
    daily.greeted_on = NOW.date()
    assert daily.check(NOW + timedelta(minutes=5)) == []           # 인사도 했고 날씨도 없으면 조용히


def test_briefing_respects_quiet_hours(tmp_path):
    daily = DailyBriefingTrigger(lambda: state(), lambda: "날씨", started_at=NOW)
    m = NoticeManager([daily], tmp_path / "n.json")
    assert m.poll(datetime(2026, 12, 1, 6, 30)) == []               # 새벽엔 미뤘다가
    assert len(m.poll(datetime(2026, 12, 1, 8, 1))) == 1            # 8시 넘어서


# ── 서운함 ────────────────────────────────────────────────
def test_lonely_after_six_hours_only_once(tmp_path):
    s = state(last_seen=NOW - timedelta(hours=7))
    m = NoticeManager([LonelyTrigger(lambda: s)], tmp_path / "n.json")
    assert len(m.poll(NOW)) == 1
    assert m.poll(NOW + timedelta(hours=1)) == []
    s.last_interaction = NOW + timedelta(hours=1)                    # 말을 걸었다가
    assert m.poll(NOW + timedelta(hours=8)) != []                    # 또 오래 방치하면 다시


def test_lonely_not_before_six_hours():
    assert LonelyTrigger(lambda: state(last_seen=NOW - timedelta(hours=5))).check(NOW) == []


@pytest.mark.parametrize("mood, emotion, word", [(10, "neutral", "기다리고"), (-30, "sad", "심심"), (-70, "angry", "흥")])
def test_lonely_tone_follows_mood(mood, emotion, word):
    [n] = LonelyTrigger(lambda: state(mood=mood, last_seen=NOW - timedelta(hours=8))).check(NOW)
    assert n.emotion == emotion and word in n.text


# ── 에너지 부족 ───────────────────────────────────────────
def test_low_energy_once_a_day():
    s = state(energy=10)
    [n] = LowEnergyTrigger(lambda: s).check(NOW)
    assert "충전" in n.text and n.emotion == "sleepy"
    assert LowEnergyTrigger(lambda: state(energy=50)).check(NOW) == []


# ── 쉬는 시간 ─────────────────────────────────────────────
class FakeIdle:
    def __init__(self):
        self.value = 0.0

    def __call__(self):
        return self.value


def test_break_reminder_after_two_hours_of_work():
    idle = FakeIdle()
    t = BreakReminderTrigger(lambda: state(), idle)
    assert t.check(NOW) == []                                       # 작업 시작 기록
    assert t.check(NOW + timedelta(minutes=119)) == []
    [n] = t.check(NOW + timedelta(minutes=121))
    assert "2시간째" in n.text and "기지개" in n.text


def test_break_resets_when_away():
    idle = FakeIdle()
    t = BreakReminderTrigger(lambda: state(), idle)
    t.check(NOW)
    idle.value = 10 * 60                                             # 10분 자리 비움
    assert t.check(NOW + timedelta(minutes=90)) == []
    idle.value = 0
    t.check(NOW + timedelta(minutes=100))                            # 다시 시작
    assert t.check(NOW + timedelta(minutes=200)) == []               # 새로 센 지 100분 → 아직


def test_break_repeats_every_two_hours(tmp_path):
    idle = FakeIdle()
    m = NoticeManager([BreakReminderTrigger(lambda: state(), idle)], tmp_path / "n.json")
    m.poll(NOW)
    said = [m.poll(NOW + timedelta(minutes=k)) for k in (121, 150, 241)]
    assert [len(x) for x in said] == [1, 0, 1]


def test_break_sulky_tone():
    idle = FakeIdle()
    t = BreakReminderTrigger(lambda: state(mood=-40), idle)
    t.check(NOW)
    [n] = t.check(NOW + timedelta(hours=3))
    assert n.emotion == "sad" and "저는 안 보네요" in n.text


def test_break_off_when_idle_unknown():
    t = BreakReminderTrigger(lambda: state(), lambda: None)
    assert t.check(NOW) == [] and t.check(NOW + timedelta(hours=5)) == []


# ── 날씨 한 줄 ────────────────────────────────────────────
def test_format_weather_line():
    assert format_weather_line(WEATHER) == "오늘 서울은(는) 맑음, -1°C~8°C예요."
    rainy = {**WEATHER, "오늘": {**WEATHER["오늘"], "강수확률": "70%"}}
    assert "우산" in format_weather_line(rainy)


def wait_for(cond, timeout=2.0):
    end = time_module.time() + timeout
    while time_module.time() < end and not cond():
        time_module.sleep(0.01)


def test_weather_line_fetches_in_background_once_a_day():
    calls = []
    w = WeatherLine(lambda: calls.append(1) or WEATHER)
    w.get(date(2026, 12, 1))                                        # 배경에서 가져오기 시작
    wait_for(lambda: w.day == date(2026, 12, 1))
    assert "맑음" in w.get(date(2026, 12, 1))
    assert len(calls) == 1


def test_weather_line_failure_gives_none():
    def boom():
        raise OSError("네트워크 끊김")
    w = WeatherLine(boom)
    w.get(date(2026, 12, 1))
    wait_for(lambda: w.day is not None)
    assert w.get(date(2026, 12, 1)) is None
