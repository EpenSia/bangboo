"""기념일 트리거, 작별 인사, '종료해줘' 알아듣기."""

from datetime import datetime, timedelta

import pytest

from desktop.ui_logic import voice_toggle, wants_quit
from logic_core.anniversary import AnniversaryTrigger, find_anniversaries, parse_month_day
from logic_core.proactive import farewell_text
from logic_core.state import BangbooState


@pytest.mark.parametrize("text, md", [
    ("12월 8일", (12, 8)), ("1995년 12월 8일", (12, 8)), ("1995-12-08", (12, 8)), ("1995.12.8", (12, 8)),
    ("12/8", (12, 8)), ("3.14", (3, 14)), ("2월 29일", (2, 29)),
    ("음력 8월 15일", None), ("2월 30일", None), ("13월 1일", None), ("모름", None), ("10,000원", None),
])
def test_parse_month_day(text, md):
    assert parse_month_day(text) == md


def test_find_anniversaries():
    found = find_anniversaries({"생일": "12월 8일", "엄마 생일": "3/14", "결혼기념일": "2020-05-23",
                                "근황": "이직 준비 중", "아빠 생신": "음력 1월 1일", "좋아하는 날": "12월 25일"})
    assert [(a.what, a.ref.month, a.ref.day, a.owner) for a in found] == [
        ("생일", 12, 8, True), ("엄마 생일", 3, 14, False), ("결혼기념일", 5, 23, False)]


def check(facts, when):
    return AnniversaryTrigger(lambda: facts).check(when)


def test_owner_birthday_only_on_the_day():
    facts = {"생일": "12월 8일"}
    assert check(facts, datetime(2026, 12, 7, 9)) == []
    [n] = check(facts, datetime(2026, 12, 8, 9))
    assert "생일 축하해요" in n.text and n.id == "event:fact:생일:2026-12-08:d0" and n.priority == "warn"
    assert check(facts, datetime(2027, 12, 8, 9))[0].id.endswith("2027-12-08:d0")   # 해마다 다시


def test_others_day_before_and_day():
    facts = {"엄마 생일": "3월 14일"}
    [n] = check(facts, datetime(2027, 3, 13, 10))
    assert "내일은 엄마 생일이에요" in n.text and n.id.endswith(":d1")
    [n] = check(facts, datetime(2027, 3, 14, 10))
    assert "오늘은 엄마 생일이에요" in n.text


def test_day_before_across_new_year_and_leap_day():
    [n] = check({"친구 생일": "1월 1일"}, datetime(2026, 12, 31, 10))
    assert n.id == "event:fact:친구 생일:2027-01-01:d1"
    [n] = check({"동생 생일": "2월 29일"}, datetime(2027, 2, 28, 10))      # 평년에는 28일
    assert "오늘은 동생 생일" in n.text


def state(mood=0, energy=80):
    s = BangbooState()
    s.mood, s.energy = mood, energy
    return s


@pytest.mark.parametrize("hour, word, emotion", [
    (23, "좋은 꿈", "sleepy"), (2, "좋은 꿈", "sleepy"), (9, "힘내요", "happy"),
    (14, "수고했어요", "happy"), (19, "저녁", "happy"),
])
def test_farewell_by_time(hour, word, emotion):
    text, emo = farewell_text(state(), datetime(2026, 12, 3, hour))
    assert word in text and emo == emotion


def test_farewell_by_mood_and_energy():
    assert farewell_text(state(mood=-40), datetime(2026, 12, 3, 14))[1] == "sad"
    assert "배터리" in farewell_text(state(energy=5), datetime(2026, 12, 3, 14))[0]


@pytest.mark.parametrize("text, ok", [
    ("/quit", True), ("/exit", True), ("/종료", True), ("종료해줘", True), ("종료", True), ("이제 종료하자", True),
    ("방부 종료해줘", True), ("방부야 꺼줘", True), ("방부 이제 그만 꺼져도 돼", True), ("프로그램 종료해 줘", True),
    ("목소리 꺼줘", False), ("모니터 꺼줘", False), ("크롬 종료해줘", False), ("종료 시간 알려줘", False),
    ("이 프로그램 종료하는 법 알려줘", False), ("집중 모드 종료해줘", False),
])
def test_wants_quit(text, ok):
    assert wants_quit(text) is ok


def test_voice_toggle_still_wins_for_voice():
    assert voice_toggle("목소리 꺼줘") is False and not wants_quit("목소리 꺼줘")


def test_anniversary_not_blocked_by_daily_limit_and_comes_first(tmp_path):
    from logic_core.triggers import Notice, NoticeManager, NoticePolicy

    class Chatty:
        def check(self, now):
            return [Notice(id=f"chat:{now.minute}", text="수다")]

    mgr = NoticeManager([Chatty(), AnniversaryTrigger(lambda: {"테스트 생일": "12월 4일"})],
                        path=tmp_path / "n.json", policy=NoticePolicy(daily_limit=1))
    now = datetime(2026, 12, 3, 9, 0)
    [first] = mgr.poll(now)
    assert "내일은 테스트 생일" in first.text                 # 수다보다 먼저
    [second] = mgr.poll(now + timedelta(minutes=1))
    assert second.text == "수다"
    assert mgr.poll(now + timedelta(minutes=2)) == []         # 하루 한도(1)는 수다만 셈
    mgr2 = NoticeManager([AnniversaryTrigger(lambda: {"생일": "12월 3일"})], path=tmp_path / "n.json",
                         policy=NoticePolicy(daily_limit=1))
    assert "생일 축하" in mgr2.poll(now + timedelta(minutes=3))[0].text   # 한도를 다 써도 생일은 말함


@pytest.mark.parametrize("text", ["종료해 주세요.", "방부야 종료해줘요", "종료 시켜줘", "방부 꺼 주세요"])
def test_wants_quit_voice_endings(text):
    assert wants_quit(text)



# ── '일'(기억해줘로 저장된 문장)에서도 ─────────────────────
SAVED = datetime(2026, 12, 3, 8, 30)


def ep_check(texts, when, saved=SAVED, facts=None):
    eps = [(f"e{i}", t, saved) for i, t in enumerate(texts)]
    return AnniversaryTrigger(lambda: facts or {}, lambda: eps).check(when)


def test_episode_birthday_of_someone_day_before():
    [n] = ep_check(["12월 4일에 테스트 생일이 있어!"], datetime(2026, 12, 3, 9))
    assert "내일(12월 4일) 기억해 둔 일이 있어요: 12월 4일에 테스트 생일이 있어!" in n.text
    assert "선물" in n.text and n.counts is False


def test_episode_owner_birthday():
    eps = ["내 생일은 12월 8일이야"]
    assert ep_check(eps, datetime(2026, 12, 7, 9)) == []
    assert "생일 축하해요" in ep_check(eps, datetime(2026, 12, 8, 9))[0].text
    assert "생일 축하해요" in ep_check(["주인의 생일은 12월 8일이다"], datetime(2027, 12, 8, 9))[0].text   # 해마다


@pytest.mark.parametrize("text, word", [
    ("주인이 12월 20일에 대학 동기 모임이 있다", "장소"),
    ("1월 5일 제주도 여행 간다", "짐"),
    ("주인이 12/10 면접을 본다", "푹 자요"),
])
def test_episode_one_off_events(text, word):
    saved = SAVED
    ev_day = {"12월 20일": datetime(2026, 12, 20), "1월 5일": datetime(2027, 1, 5), "12/10": datetime(2026, 12, 10)}
    day = next(v for k, v in ev_day.items() if k in text)
    [n] = ep_check([text], day - timedelta(days=1), saved)
    assert word in n.text and "내일" in n.text
    [n] = ep_check([text], day, saved)
    assert "오늘 기억해 둔 일" in n.text
    assert ep_check([text], day.replace(year=day.year + 1), saved) == []      # 한 번짜리 일은 다음 해엔 안 알림


def test_episode_relative_and_past_and_plain():
    [n] = ep_check(["주인이 내일 면접을 본다고 했다"], datetime(2026, 12, 4, 9))
    assert "오늘 기억해 둔 일" in n.text
    assert ep_check(["주인이 12월 1일에 여행을 다녀왔다"], datetime(2027, 12, 1, 9)) == []   # 지난 일
    assert ep_check(["주인이 12월 25일을 좋아한다"], datetime(2026, 12, 25, 9)) == []        # 일정 낱말 없음
    assert ep_check(["주인이 모임을 좋아한다"], datetime(2026, 12, 25, 9)) == []              # 날짜 없음
    assert ep_check(["아빠 생신은 음력 1월 1일"], datetime(2027, 1, 1, 9)) == []


def test_same_event_in_fact_and_episode_only_once():
    ns = ep_check(["엄마 생일은 3월 14일이야", "내 생일은 12월 8일"], datetime(2027, 3, 14, 9),
                  facts={"엄마 생일": "3/14"})
    assert len(ns) == 1 and ns[0].text.startswith("오늘은 엄마 생일이에요")
    ns = ep_check(["내 생일은 12월 8일"], datetime(2026, 12, 8, 9), facts={"생일": "12월 8일"})
    assert len(ns) == 1
    ns = ep_check(["친구 생일은 3월 14일"], datetime(2027, 3, 14, 9), facts={"엄마 생일": "3/14"})
    assert len(ns) == 2                                         # 다른 사람이면 둘 다


def test_fact_with_event_word_in_value():
    [n] = check({"다음 일정": "12월 20일 대학 동기 모임"}, datetime(2026, 12, 20, 9))
    assert "오늘 기억해 둔 일이 있어요: 다음 일정 — 12월 20일 대학 동기 모임" in n.text


# ── 시각·일반 일정 ────────────────────────────────────────
from logic_core.anniversary import parse_time  # noqa: E402


@pytest.mark.parametrize("text, hm", [
    ("오후 4시부터 금식", (16, 0)), ("저녁 7시 반 모임", (19, 30)), ("오전 9시 10분", (9, 10)), ("16:30 회의", (16, 30)),
    ("밤 11시", (23, 0)), ("낮 1시", (13, 0)), ("12월 8일", None), ("오후 25시", None),
])
def test_parse_time(text, hm):
    assert parse_time(text) == hm


FAST = {"금식 일정": "2026-12-03 오후 4시부터 금식"}


def test_fact_with_date_but_no_keyword_is_announced():
    [n] = check({"건강검진 전날": "12월 10일"}, datetime(2026, 12, 9, 9))
    assert "내일(12월 10일) 기억해 둔 일이 있어요" in n.text
    [n] = check({"서류": "2026-12-05까지"}, datetime(2026, 12, 5, 9))     # 낱말 없어도 사실이면
    assert "오늘 기억해 둔 일이 있어요: 서류 — 2026-12-05까지" in n.text


def test_timed_event_morning_soon_and_after():
    [n] = check(FAST, datetime(2026, 12, 3, 8, 55))
    assert n.text.startswith("오늘 오후 4시 기억해 둔 일이 있어요: 금식 일정") and n.id.endswith(":d0")
    [n] = check(FAST, datetime(2026, 12, 3, 15, 10))
    assert n.text.startswith("곧이에요! 오후 4시에") and n.id.endswith(":soon")
    assert check(FAST, datetime(2026, 12, 3, 16, 5)) == []                # 이미 시작
    [n] = check(FAST, datetime(2026, 12, 2, 20))
    assert "내일(12월 3일 오후 4시)" in n.text
    assert check(FAST, datetime(2027, 12, 3, 9)) == []                    # 연도가 있는 한 번짜리


def test_episode_general_keyword():
    [n] = ep_check(["주인이 12월 4일 오전 9시에 건강검진 예정이다"], datetime(2026, 12, 3, 9))
    assert "내일(12월 4일 오전 9시)" in n.text and "미리 알려" in n.text
    assert ep_check(["주인이 12월 4일 날씨가 좋았다고 했다"], datetime(2026, 12, 3, 9)) == []


def test_morning_then_soon_both_delivered(tmp_path):
    from logic_core.triggers import NoticeManager
    mgr = NoticeManager([AnniversaryTrigger(lambda: FAST)], path=tmp_path / "n.json")
    assert mgr.poll(datetime(2026, 12, 3, 9))[0].id.endswith(":d0")
    assert mgr.poll(datetime(2026, 12, 3, 9, 1)) == []
    assert mgr.poll(datetime(2026, 12, 3, 15, 0))[0].id.endswith(":soon")
