"""일정·알림 테스트: 시간 해석, 저장, 울리기(놓친 알림·반복), 도구, 명령."""

from datetime import datetime, timedelta

import pytest

from logic_core.commands import handle_command
from logic_core.reminders import (
    ReminderStore, alarm_text, describe, format_time, make_reminder_tools, parse_when,
)
from logic_core.tools import ToolError, ToolRegistry

MON = datetime(2026, 11, 30, 14, 10)   # 월요일 오후 2:10
SAT = datetime(2026, 12, 5, 10, 0)     # 토요일 오전 10:00


def when(text, now=MON):
    due, repeat = parse_when(text, now)
    return due.strftime("%m-%d %H:%M"), repeat


# ── 시간 해석 ──────────────────────────────────────
@pytest.mark.parametrize("text, expected", [
    ("30분 뒤", "11-30 14:40"),
    ("10분 후에", "11-30 14:20"),
    ("5분쯤 뒤에", "11-30 14:15"),
    ("1시간 반 후", "11-30 15:40"),
    ("두 시간 있다가", "11-30 16:10"),
    ("반 시간 뒤", "11-30 14:40"),
    ("3일 뒤", "12-03 14:10"),
])
def test_relative(text, expected):
    assert when(text) == (expected, None)


@pytest.mark.parametrize("text, expected", [
    ("오후 3시 30분", "11-30 15:30"),          # '오후'의 '후'를 '~후'로 착각하지 않음
    ("3시", "11-30 15:00"),                    # 오전·오후 없으면 지금부터 가장 가까운 시각
    ("9시", "11-30 21:00"),
    ("오늘 9시", "11-30 21:00"),
    ("15:30", "11-30 15:30"),
    ("오늘 밤 11시", "11-30 23:00"),
    ("자정", "12-01 00:00"),
    ("내일 3시", "12-01 15:00"),                # 날짜를 말하면 생활 시간: 1~6시는 오후
    ("내일 오전 9시", "12-01 09:00"),
    ("내일 아침 7시", "12-01 07:00"),
    ("내일 12시", "12-01 12:00"),
    ("모레 오후 2시", "12-02 14:00"),
    ("금요일 10시", "12-04 10:00"),
    ("다음 주 월요일 9시", "12-07 09:00"),
    ("12월 25일 10시", "12-25 10:00"),
    ("2026-12-25 10:00", "12-25 10:00"),
])
def test_absolute(text, expected):
    assert when(text) == (expected, None)


@pytest.mark.parametrize("text, now, expected, repeat", [
    ("매일 9시", MON, "12-01 09:00", "daily"),            # 반복은 생활 시간 (오전 9시)
    ("매일 오후 10시", MON, "11-30 22:00", "daily"),
    ("매일 7시 30분", MON, "12-01 07:30", "daily"),
    ("평일 8시 반", MON, "12-01 08:30", "weekdays"),
    ("평일 9시", SAT, "12-07 09:00", "weekdays"),         # 토요일에 말하면 월요일부터
    ("매주 금요일 10시", MON, "12-04 10:00", "weekly"),
    ("월요일마다 9시", MON, "12-07 09:00", "weekly"),
])
def test_repeat(text, now, expected, repeat):
    assert when(text, now) == (expected, repeat)


@pytest.mark.parametrize("text, message", [
    ("내일", "몇 시"),
    ("몰라", "알아듣지 못했어요"),
    ("오늘 1시", "이미 지난"),
    ("", "언제"),
    ("매일 30분 뒤", "같이 쓸 수 없어요"),
    ("2028-01-01 10:00", "1년"),
])
def test_bad_input(text, message):
    with pytest.raises(ValueError, match=message):
        parse_when(text, MON)


def test_format_time():
    assert format_time(datetime(2026, 11, 30, 15, 0), MON) == "오늘 오후 3:00"
    assert format_time(datetime(2026, 12, 1, 9, 5), MON) == "내일 오전 9:05"
    assert format_time(datetime(2026, 12, 4, 0, 0), MON) == "12월 4일(금) 오전 12:00"
    assert format_time(datetime(2027, 1, 2, 12, 0), MON) == "2027년 1월 2일(토) 오후 12:00"


# ── 저장소 ──────────────────────────────────────────
@pytest.fixture
def store(tmp_path):
    return ReminderStore(tmp_path / "reminders.json")


def test_add_list_cancel_and_persist(store, tmp_path):
    a = store.add("물 마시기", "30분 뒤", MON)
    b = store.add("회의", "내일 오전 10시", MON)
    assert (a.id, b.id) == ("r1", "r2")
    assert [r.message for r in ReminderStore(tmp_path / "reminders.json").list()] == ["물 마시기", "회의"]
    assert store.cancel("[r1]").message == "물 마시기"
    assert store.cancel("r1") is None
    assert store.add("다시", "1시간 뒤", MON).id == "r1"          # 빈 번호 재사용


def test_pop_due_one_shot(store):
    store.add("물 마시기", "30분 뒤", MON)
    assert store.pop_due(MON + timedelta(minutes=29)) == []
    [d] = store.pop_due(MON + timedelta(minutes=30, seconds=10))
    assert not d.late and alarm_text(d, MON) == "알려 드릴 시간이에요! 물 마시기"
    assert store.list() == [] and store.pop_due(MON + timedelta(hours=1)) == []


def test_missed_while_pc_off_is_late(store):
    store.add("약속", "오후 3시", MON)
    [d] = store.pop_due(MON.replace(hour=18))                     # 3시간 뒤에 켬
    assert d.late and "늦었지만" in alarm_text(d, MON.replace(hour=18)) and "오후 3:00" in alarm_text(d, MON)


def test_daily_repeat_rings_once_and_moves_on(store):
    store.add("스트레칭", "매일 9시", MON)
    [d] = store.pop_due(datetime(2026, 12, 4, 20, 0))             # 4일 동안 꺼져 있었어도 한 번만
    assert d.late
    [r] = store.list()
    assert r.due_at == datetime(2026, 12, 5, 9, 0)                # 다음 시각으로


def test_weekdays_repeat_skips_weekend(store):
    store.add("출근 준비", "평일 8시", datetime(2026, 12, 4, 9, 0))   # 금요일 9시에 등록
    [r] = store.list()
    assert r.due_at == datetime(2026, 12, 7, 8, 0)                # 다음 월요일
    store.pop_due(datetime(2026, 12, 7, 8, 0, 30))
    assert store.list()[0].due_at == datetime(2026, 12, 8, 8, 0)


def test_limits_and_bad_message(store):
    with pytest.raises(ValueError, match="무엇을"):
        store.add("  ", "30분 뒤", MON)
    for i in range(100):
        store.add(f"알림{i}", "30분 뒤", MON)
    with pytest.raises(ValueError, match="100개"):
        store.add("하나 더", "30분 뒤", MON)


def test_broken_file_is_kept_aside(tmp_path):
    path = tmp_path / "reminders.json"
    path.write_bytes("{깨짐".encode("cp949"))
    assert ReminderStore(path).list() == []
    assert (tmp_path / "reminders.broken.json").exists()           # 지우지 않고 옆에 남김


# ── 도구·명령 ────────────────────────────────────────
@pytest.fixture
def tools(store):
    reg = ToolRegistry()
    for t in make_reminder_tools(store, now=lambda: MON):
        reg.register(t)
    return reg


def test_tools(tools):
    ok = tools.get("set_reminder").func({"message": "회의", "when": "내일 오후 3시"})
    assert "[r1] 내일 오후 3:00 — 회의" in ok
    with pytest.raises(ToolError, match="알아듣지"):
        tools.get("set_reminder").func({"message": "회의", "when": "언젠가"})
    assert "회의" in tools.get("list_reminders").func({})
    assert "지웠어요" in tools.get("cancel_reminder").func({"id": "r1"})
    assert tools.get("list_reminders").func({}) == "등록된 알림이 없어요."
    assert all(tools.get(n).permission == "free" for n in ("set_reminder", "list_reminders", "cancel_reminder"))


class FakeCore:
    def __init__(self, tools):
        self.tools = tools


def test_reminders_command(tools):
    core = FakeCore(tools)
    assert handle_command(core, "/reminders") == "등록된 알림이 없어요."
    tools.get("set_reminder").func({"message": "물", "when": "30분 뒤"})
    assert "물" in handle_command(core, "/알림")
    assert "지웠어요" in handle_command(core, "/reminders cancel r1")
    assert "없어요" in handle_command(core, "/reminders cancel r9")
    assert "사용법" in handle_command(core, "/reminders add 물")


def test_describe_repeat(store):
    r = store.add("스트레칭", "평일 9시", MON)
    assert describe(r, MON) == "[r1] 내일 오전 9:00 — 스트레칭, 평일마다 반복"
