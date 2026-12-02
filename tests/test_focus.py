"""집중 모드 (뽀모도로) 타이머·명령·도구."""

from datetime import datetime, timedelta

import pytest

from logic_core.focus import (
    FocusTimer, make_focus_tool, minutes_text, mmss, parse_focus_command, start_text,
)
from logic_core.tools import ToolError


class Clock:
    def __init__(self, start=datetime(2026, 12, 3, 9, 0, 0)):
        self.t = start

    def __call__(self):
        return self.t

    def add(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def timer(tmp_path, clock):
    return FocusTimer(tmp_path / "focus.json", now=clock)


def test_mmss_and_minutes_text():
    assert mmss(0) == "0:00" and mmss(59.2) == "1:00" and mmss(1500) == "25:00"
    assert minutes_text(25) == "25분" and minutes_text(60) == "1시간" and minutes_text(95) == "1시간 35분"


def test_single_round_focus_then_break_then_done(timer, clock):
    s = timer.start(25, 5, 1, "보고서", dnd_before=False)
    assert timer.focusing and timer.badge() == "🍅 25:00"
    assert "'보고서' 25분 집중 시작!" in start_text(s) and "5분 쉬어요" in start_text(s)
    clock.add(minutes=24, seconds=59)
    assert timer.poll() == [] and timer.badge() == "🍅 0:01"
    clock.add(seconds=1)
    [e] = timer.poll()
    assert e.kind == "break" and "25분 집중 끝" in e.text and "쉬고 나면 끝" in e.text
    assert not timer.focusing and timer.badge() == "☕ 5:00"
    assert timer.today_minutes() == 25
    clock.add(minutes=5)
    [e] = timer.poll()
    assert e.kind == "done" and "오늘 모두 25분" in e.text
    assert not timer.active and timer.badge() == ""
    assert timer.take_dnd_restore() is False and timer.take_dnd_restore() is None


def test_rounds_and_no_break(timer, clock):
    timer.start(10, 0, 2)
    clock.add(minutes=10)
    [e] = timer.poll()
    assert e.kind == "focus" and "2번째 집중" in e.text
    assert timer.badge() == "🍅 10:00 2/2"
    clock.add(minutes=10)
    [e] = timer.poll()
    assert e.kind == "done" and timer.today_minutes() == 20
    assert timer.history["2026-12-03"]["sessions"] == 2


def test_catch_up_after_being_off_reports_only_last(timer, clock):
    timer.start(25, 5, 2)
    clock.add(hours=3)
    events = timer.poll()
    assert len(events) == 1 and events[0].kind == "done"
    assert timer.today_minutes() == 50


def test_pause_resume_extend(timer, clock):
    timer.start(25, 5)
    clock.add(minutes=10)
    timer.pause()
    assert timer.badge() == "⏸ 15:00"
    clock.add(hours=1)                    # 멈춘 동안은 흐르지 않음
    assert timer.poll() == [] and timer.badge() == "⏸ 15:00"
    with pytest.raises(ToolError):
        timer.pause()
    timer.resume()
    assert timer.badge() == "🍅 15:00"
    timer.extend(5)
    assert timer.badge() == "🍅 20:00" and timer.session.focus_min == 30
    with pytest.raises(ToolError):
        timer.resume()


def test_stop_records_partial_minutes_and_restores_dnd(timer, clock):
    timer.start(25, 5, dnd_before=True)
    clock.add(minutes=12, seconds=30)
    done, before = timer.stop()
    assert done == 12 and before is True
    assert timer.today_minutes() == 12 and timer.history["2026-12-03"]["sessions"] == 0
    assert timer.take_dnd_restore() is True
    with pytest.raises(ToolError):
        timer.stop()


def test_start_twice_and_clamping(timer):
    s = timer.start(999, -3, 50)
    assert (s.focus_min, s.break_min, s.rounds) == (180, 0, 8)
    with pytest.raises(ToolError, match="이미 집중 모드"):
        timer.start()


def test_persisted_across_restart(tmp_path, clock):
    path = tmp_path / "focus.json"
    a = FocusTimer(path, now=clock)
    a.start(25, 5, 1, "공부", dnd_before=False)
    clock.add(minutes=5)
    b = FocusTimer(path, now=clock)
    assert b.active and b.session.task == "공부" and b.badge() == "🍅 20:00"
    assert b.session.dnd_before is False


def test_broken_file_is_ignored(tmp_path, clock):
    path = tmp_path / "focus.json"
    path.write_text("{not json", encoding="utf-8")
    assert not FocusTimer(path, now=clock).active
    path.write_text('{"session": {"phase": "focus", "ends": "nope"}, "history": []}', encoding="utf-8")
    t = FocusTimer(path, now=clock)
    assert not t.active and t.history == {}


def test_history_keeps_30_days(tmp_path, clock):
    t = FocusTimer(tmp_path / "f.json", now=clock)
    t.history = {"2026-10-01": {"minutes": 50, "sessions": 2}}
    t.start(1, 0)
    clock.add(minutes=1)
    t.poll()
    assert "2026-10-01" not in t.history and t.today_minutes() == 1


def test_phase_key_changes_on_transition(timer, clock):
    assert timer.phase_key() is None
    timer.start(1, 1)
    k1 = timer.phase_key()
    clock.add(minutes=1)
    timer.poll()
    assert timer.phase_key() != k1 and timer.phase_key()[0] == "break"


@pytest.mark.parametrize("text, expect", [
    ("/focus", ("status", 25, 5, 1)),
    ("/focus 50", ("start", 50, 5, 1)),
    ("/focus 50 10 4", ("start", 50, 10, 4)),
    ("/집중 30분 0", ("start", 30, 0, 1)),
    ("/focus start", ("start", 25, 5, 1)),
    ("/focus stop", ("stop", 25, 5, 1)),
    ("/focus 그만", ("stop", 25, 5, 1)),
    ("/focus pause", ("pause", 25, 5, 1)),
    ("/focus resume", ("resume", 25, 5, 1)),
])
def test_parse_focus_command(text, expect):
    c = parse_focus_command(text)
    assert (c.action, c.minutes, c.break_minutes, c.rounds) == expect


@pytest.mark.parametrize("text", ["/focus abc", "/focus 0", "/focus 25 99", "/focus 25 5 9", "/focus 1 2 3 4", "/dnd"])
def test_parse_focus_command_errors(text):
    with pytest.raises(ValueError):
        parse_focus_command(text)


def test_focus_tool(timer, clock):
    changes = []
    tool = make_focus_tool(timer, on_start=lambda: False, on_change=lambda: changes.append(1))
    assert tool.permission == "notify"
    assert tool.action_text({"action": "start", "minutes": 50}) == "50분 집중 모드를 시작할게요."
    out = tool.func({"action": "start", "minutes": 50, "break_minutes": 10, "task": "코딩 테스트"})
    assert "'코딩 테스트' 50분 집중 시작" in out and timer.session.dnd_before is False
    assert "남았어요" in tool.func({"action": "status"})
    assert tool.action_text({"action": "status"}) == ""          # 상태 보기는 말풍선 알림 없이
    clock.add(minutes=20)
    assert "멈췄어요" in tool.func({"action": "pause"})
    assert "다시 시작" in tool.func({"action": "resume"})
    assert "늘렸어요" in tool.func({"action": "extend", "minutes": 10})
    out = tool.func({"action": "stop"})
    assert "20분 집중했어요" in out
    assert len(changes) == 5
    with pytest.raises(ToolError):
        tool.func({"action": "stop"})
    assert "꺼져 있어요" in tool.func({"action": "status"})
