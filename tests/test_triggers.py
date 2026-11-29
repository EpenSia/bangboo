"""능동 트리거(먼저 말 걸기)와 입력 기록(↑/↓) 테스트."""

from datetime import date, datetime, time, timedelta

import pytest

from desktop.ui_logic import InputHistory
from logic_core.keystore import KeyInfo
from logic_core.triggers import KeyExpiryTrigger, Notice, NoticeManager, NoticePolicy

NOON = datetime(2026, 12, 1, 12, 0)


def key_info(days_left: int | None, hint="sk-ant-…abcd") -> KeyInfo:
    expires = None if days_left is None else (NOON.date() + timedelta(days=days_left)).isoformat()
    return KeyInfo(hint=hint, registered_at="2026-11-30", expires_at=expires)


# ── API 키 만료 트리거 ────────────────────────────────────
@pytest.mark.parametrize("days, step, priority", [
    (7, "d7", "info"), (5, "d7", "info"), (3, "d3", "warn"), (2, "d3", "warn"),
    (1, "d1", "warn"), (0, "d0", "urgent"), (-1, "expired", "urgent"), (-30, "expired", "urgent"),
])
def test_key_expiry_steps(days, step, priority):
    [notice] = KeyExpiryTrigger(lambda: key_info(days)).check(NOON)
    assert notice.id.endswith(f":{step}")
    assert notice.priority == priority
    assert notice.action == "open_settings:API 키"


@pytest.mark.parametrize("days", [8, 30, None])
def test_no_notice_when_far_or_no_expiry(days):
    assert KeyExpiryTrigger(lambda: key_info(days)).check(NOON) == []


def test_notice_text_has_days():
    [notice] = KeyExpiryTrigger(lambda: key_info(5)).check(NOON)
    assert "5일" in notice.text


def test_new_key_gets_new_notice_id():
    a = KeyExpiryTrigger(lambda: key_info(3, "sk-ant-…aaaa")).check(NOON)[0]
    b = KeyExpiryTrigger(lambda: key_info(3, "sk-ant-…bbbb")).check(NOON)[0]
    assert a.id != b.id


# ── 알림 관리자 ───────────────────────────────────────────
class ListTrigger:
    def __init__(self, *notices):
        self.notices = list(notices)

    def check(self, now):
        return self.notices


class BrokenTrigger:
    def check(self, now):
        raise RuntimeError("고장")


def n(id, priority="info"):
    return Notice(id=id, text=f"알림 {id}", priority=priority)


def test_same_notice_only_once_even_after_restart(tmp_path):
    path = tmp_path / "notices.json"
    m = NoticeManager([ListTrigger(n("a"))], path)
    assert [x.id for x in m.poll(NOON)] == ["a"]
    assert m.poll(NOON + timedelta(minutes=1)) == []
    m2 = NoticeManager([ListTrigger(n("a"))], path)          # 껐다 켜도
    assert m2.poll(NOON + timedelta(hours=1)) == []


def test_one_notice_per_poll_urgent_first(tmp_path):
    m = NoticeManager([ListTrigger(n("a"), n("b", "urgent"), n("c", "warn"))], tmp_path / "x.json")
    assert [x.id for x in m.poll(NOON)] == ["b"]
    assert [x.id for x in m.poll(NOON)] == ["c"]
    assert [x.id for x in m.poll(NOON)] == ["a"]


@pytest.mark.parametrize("t, quiet", [
    (time(23, 30), True), (time(2, 0), True), (time(7, 59), True), (time(8, 0), False), (time(12, 0), False),
])
def test_quiet_hours_cross_midnight(t, quiet):
    assert NoticePolicy().is_quiet(t) is quiet


def test_quiet_hours_postpone_not_drop(tmp_path):
    m = NoticeManager([ListTrigger(n("a", "urgent"))], tmp_path / "x.json")
    night = datetime(2026, 12, 1, 23, 30)
    assert m.poll(night) == []                                       # 밤에는 미룸
    assert [x.id for x in m.poll(night + timedelta(hours=9))] == ["a"]   # 아침에 말함


def test_busy_postpones(tmp_path):
    m = NoticeManager([ListTrigger(n("a"))], tmp_path / "x.json")
    assert m.poll(NOON, busy=True) == []      # 게임 중(전체 화면)이면 미룸
    assert len(m.poll(NOON, busy=False)) == 1


def test_daily_limit_resets_next_day(tmp_path):
    notices = [n(str(i)) for i in range(4)]
    m = NoticeManager([ListTrigger(*notices)], tmp_path / "x.json", NoticePolicy(daily_limit=2))
    assert len(m.poll(NOON)) == 1 and len(m.poll(NOON)) == 1
    assert m.poll(NOON) == []                                  # 오늘 한도 다 씀
    assert len(m.poll(NOON + timedelta(days=1))) == 1          # 다음 날 다시


def test_urgent_ignores_daily_limit(tmp_path):
    m = NoticeManager([ListTrigger(n("a"), n("u", "urgent"))], tmp_path / "x.json", NoticePolicy(daily_limit=0))
    assert [x.id for x in m.poll(NOON)] == ["u"]
    assert m.poll(NOON) == []


def test_do_not_disturb_only_urgent_and_persists(tmp_path):
    path = tmp_path / "x.json"
    m = NoticeManager([ListTrigger(n("a"), n("u", "urgent"))], path)
    m.set_do_not_disturb(True)
    assert [x.id for x in m.poll(NOON)] == ["u"]
    assert m.poll(NOON) == []
    assert NoticeManager([], path).do_not_disturb is True


def test_broken_trigger_does_not_stop_others(tmp_path):
    m = NoticeManager([BrokenTrigger(), ListTrigger(n("a"))], tmp_path / "x.json")
    assert [x.id for x in m.poll(NOON)] == ["a"]


def test_broken_state_file(tmp_path):
    path = tmp_path / "x.json"
    path.write_bytes("{깨짐".encode("cp949"))
    assert NoticeManager([], path).do_not_disturb is False


def test_key_expiry_end_to_end(tmp_path):
    """키 만료 D-7 → D-3 → 당일 → 만료 순서로 하루씩 지나며 각 단계가 한 번씩."""
    expires = NOON.date() + timedelta(days=7)
    info = KeyInfo(hint="sk-ant-…abcd", expires_at=expires.isoformat())
    m = NoticeManager([KeyExpiryTrigger(lambda: info)], tmp_path / "x.json")
    said = []
    for day in range(10):
        now = NOON + timedelta(days=day)
        said += [x.id.split(":")[-1] for x in m.poll(now)]
        said += [x.id.split(":")[-1] for x in m.poll(now + timedelta(hours=1))]
    assert said == ["d7", "d3", "d1", "d0", "expired"]


# ── 입력 기록 ─────────────────────────────────────────────
def make_history(tmp_path, *items):
    h = InputHistory(tmp_path / "h.json")
    for item in items:
        h.add(item)
    return h


def test_up_goes_back_and_stops_at_oldest(tmp_path):
    h = make_history(tmp_path, "첫째", "둘째", "셋째")
    assert h.previous("") == "셋째"
    assert h.previous("셋째") == "둘째"
    assert h.previous("둘째") == "첫째"
    assert h.previous("첫째") == "첫째"


def test_down_returns_to_draft(tmp_path):
    h = make_history(tmp_path, "첫째", "둘째")
    assert h.previous("쓰던 글") == "둘째"
    assert h.previous("둘째") == "첫째"
    assert h.next("첫째") == "둘째"
    assert h.next("둘째") == "쓰던 글"          # 끝까지 내려오면 쓰던 글이 돌아옴
    assert h.next("쓰던 글") == "쓰던 글"


def test_empty_history_keeps_text(tmp_path):
    h = InputHistory(tmp_path / "h.json")
    assert h.previous("그대로") == "그대로"
    assert h.next("그대로") == "그대로"


def test_consecutive_duplicates_and_blank_skipped(tmp_path):
    h = make_history(tmp_path, "날씨", "날씨", "  ", "메모장 켜줘", "날씨")
    assert h.items == ["날씨", "메모장 켜줘", "날씨"]


def test_sending_resets_navigation(tmp_path):
    h = make_history(tmp_path, "첫째", "둘째")
    h.previous("")
    h.previous("둘째")
    h.add("첫째")                               # 불러온 말을 다시 보냄
    assert h.previous("") == "첫째"             # 다시 가장 최근부터


def test_history_persists_and_is_capped(tmp_path):
    h = InputHistory(tmp_path / "h.json", max_items=3)
    for i in range(5):
        h.add(f"말{i}")
    assert InputHistory(tmp_path / "h.json", max_items=3).items == ["말2", "말3", "말4"]
