"""방부가 먼저 한 말(인사·알림)을 다음 대화에서 Claude가 알고 이어서 답하는지."""

from datetime import datetime, timedelta

from logic_core.core import CACHE_MARK, REMARK_KEEP, LogicCore, Remark, remarks_prompt
from logic_core.proactive import (
    DailyBriefingTrigger, LonelyTrigger, LowEnergyTrigger, greeting_reason, greeting_text,
)
from logic_core.state import BangbooState
from tests.test_core import FakeLLM, answer

NOW = datetime(2026, 12, 11, 13, 31)


def state(mood=20, energy=80, last_seen=NOW):
    return BangbooState(mood=mood, energy=energy, last_update=NOW, last_interaction=last_seen)


# ── 인사를 고른 이유 ──────────────────────────────────────
def test_sulky_greeting_reason_says_when_and_how_long():
    s = state(mood=-30, last_seen=datetime(2026, 12, 11, 2, 10))
    text, _ = greeting_text(s, NOW)
    assert "서운" in text
    reason = greeting_reason(s, NOW)
    assert "오늘 02:10" in reason and "11시간" in reason and "서운" in reason


def test_sulky_reason_from_yesterday():
    reason = greeting_reason(state(mood=-30, last_seen=datetime(2026, 12, 10, 23, 40)), NOW)
    assert "어제 23:40" in reason and "13시간" in reason


def test_long_absence_reason():
    reason = greeting_reason(state(mood=-40, last_seen=NOW - timedelta(days=3)), NOW)
    assert "3일 만" in reason and "서운" in reason


def test_normal_greeting_has_no_special_reason():
    assert greeting_reason(state(), NOW) == ""


def test_low_energy_reason():
    assert "충전" in greeting_reason(state(energy=5), NOW)


# ── 알림의 이유 ───────────────────────────────────────────
def test_lonely_notice_has_reason():
    [n] = LonelyTrigger(lambda: state(mood=-30, last_seen=NOW - timedelta(hours=8))).check(NOW)
    assert "8시간" in n.reason


def test_low_energy_notice_has_reason():
    [n] = LowEnergyTrigger(lambda: state(energy=5)).check(NOW)
    assert "충전" in n.reason


def test_briefing_reason_follows_greeting():
    s = state(mood=-30, last_seen=NOW - timedelta(hours=11))
    t = DailyBriefingTrigger(lambda: s, lambda: "서울은 맑음이에요.", started_at=NOW - timedelta(hours=1))
    [n] = t.check(NOW)
    assert "서운" in n.text and "11시간" in n.reason
    t.greeted_on = NOW.date()
    [n2] = t.check(NOW + timedelta(minutes=1))
    assert "날씨" in n2.reason


# ── 프롬프트에 실리기 ─────────────────────────────────────
def test_remark_goes_into_next_prompt_dynamic_part(tmp_path):
    core = LogicCore(FakeLLM(answer()), data_dir=tmp_path, now=NOW)
    core.note_remark("…왔어요? 저 좀 서운했던 거 알아요?", "마지막으로 이야기한 오늘 02:10 이후 11시간 넘게 말을 못 해서", now=NOW)
    system = core.build_system_prompt("무슨 일 있니?", NOW + timedelta(minutes=1))
    static, dynamic = system.split(CACHE_MARK)
    assert "[방부가 먼저 한 말]" in dynamic and "서운했던 거 알아요" in dynamic and "11시간" in dynamic
    assert "13:31" in dynamic
    assert "먼저 한 말" not in static          # 캐시되는 앞부분은 그대로


def test_remark_is_sent_with_the_real_api_call(tmp_path):
    llm = FakeLLM(answer())
    core = LogicCore(llm, data_dir=tmp_path, now=NOW)
    core.note_remark("…왔어요? 저 좀 서운했던 거 알아요?", "오래 못 봐서", now=NOW)
    core.talk("우리 아까 새벽에 보고 다시 보는 건데???", now=NOW + timedelta(minutes=1))
    assert "서운했던 거 알아요" in llm.calls[-1]["system"]


def test_no_block_without_remarks(tmp_path):
    core = LogicCore(FakeLLM(answer()), data_dir=tmp_path, now=NOW)
    assert "먼저 한 말" not in core.build_system_prompt("안녕", NOW)


def test_old_remarks_expire_and_only_recent_kept():
    rs = [Remark(at=NOW - timedelta(hours=4), text="아주 옛날 말")]
    rs += [Remark(at=NOW - timedelta(minutes=10 * i), text=f"말{i}") for i in range(5, 0, -1)]
    out = remarks_prompt(rs, NOW)
    assert "아주 옛날 말" not in out
    assert out.count("\n- ") == REMARK_KEEP and "말1" in out and "말5" not in out


def test_empty_text_ignored_and_list_bounded(tmp_path):
    core = LogicCore(FakeLLM(answer()), data_dir=tmp_path, now=NOW)
    core.note_remark("   ")
    assert core.remarks == []
    for i in range(50):
        core.note_remark(f"말{i}", now=NOW)
    assert len(core.remarks) <= REMARK_KEEP * 3


def test_rule_says_not_to_repeat_what_was_already_said():
    out = remarks_prompt([Remark(at=NOW, text="오늘 날씨 알려 드릴게요. 맑음이에요.")], NOW)
    assert "되풀이하지" in out
